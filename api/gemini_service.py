# =============================================================================
# api/gemini_service.py  -  Section 2  (v6 - résolution récursive des CSV)
#
# CORRECTIONS v6 :
# 1. Timeout httpx : HttpOptions(timeout=ms) au lieu de config={"timeout": s}
# 2. appeler_gemini() utilise asyncio.to_thread() quand event loop détecté
# 3. Clés 403 sautées immédiatement (PERMISSION_DENIED = projet suspendu)
# 4. Compatible google-genai >= 1.0
#
# CORRECTION v5 - RÉSOLUTION RÉCURSIVE DES CHEMINS CSV :
#   Le nettoyeur (S1) place les CSV dans des sous-dossiers :
#     data_structure/exportations_madagascar/exportations_madagascar.csv
#   Ce fichier résout maintenant les CSV récursivement dans data_structure/.
#
# Nouvelles fonctions :
#   _decouvrir_tous_csvs()   → liste tous les CSV dans data_structure/ (récursif)
#   _resoudre_chemin_csv()   → trouve un CSV par son nom (stem) dans les sous-dossiers
#
# NOUVEAUTÉS v4 - HISTORIQUE HORODATÉ :
#   • Chaque question est sauvegardée avec sa date et heure exacte
#   • Les réponses ne s'écrasent plus jamais
#   • 3 fichiers de sortie :
#       - S2_analyse_YYYYMMDD_HHMMSS.json  ← fichier individuel horodaté
#       - S2_historique.json               ← toutes les Q&R cumulées
#       - S2_historique.txt                ← version lisible (append)
#
# MODE FALLBACK INTÉGRÉ (v3) :
#   Si Gemini est indisponible (quota/réseau), le script continue en mode
#   "analyse locale" - Pandas génère lui-même le rapport structuré.
#
#   --mode auto      (défaut) : Gemini si disponible, fallback sinon
#   --mode gemini    : Gemini uniquement, erreur si indisponible
#   --mode local     : analyse locale Pandas uniquement, jamais Gemini
#
# USAGE :
#   python api/gemini_service.py
#   python api/gemini_service.py --mode local
#   python api/gemini_service.py --mode gemini
#   python api/gemini_service.py --test_cles
#   python api/gemini_service.py --question "Quel secteur ?"
#   python api/gemini_service.py --historique
#   python api/gemini_service.py --input data_structure/exportations_madagascar/exportations_madagascar.csv
# =============================================================================

import pandas as pd
import numpy as np
import json
import os
import sys
import argparse
import time
import asyncio

from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv

try:
    from google import genai
    from google.genai import types as genai_types
    SDK_DISPONIBLE = True
except ImportError:
    SDK_DISPONIBLE = False

# =============================================================================
# CHEMINS ET CONFIGURATION
# =============================================================================
RACINE_PROJET   = Path(__file__).resolve().parent.parent
DOSSIER_DATA    = RACINE_PROJET / "data_structure"
DOSSIER_EXPORTS = RACINE_PROJET / "exports"

load_dotenv(RACINE_PROJET / ".env")

TIMEOUT_PAR_CLE = 25   # secondes par clé

VERT  = "\033[92m"
ROUGE = "\033[91m"
JAUNE = "\033[93m"
BLEU  = "\033[94m"
CYAN  = "\033[96m"
RESET = "\033[0m"
GRAS  = "\033[1m"


def titre(msg):
    print(f"\n{BLEU}{GRAS}{'='*60}{RESET}")
    print(f"{BLEU}{GRAS}  {msg}{RESET}")
    print(f"{BLEU}{GRAS}{'='*60}{RESET}")

def ok(msg):   print(f"  {VERT}✓ {msg}{RESET}")
def warn(msg): print(f"  {JAUNE}⚠ {msg}{RESET}")
def err(msg):  print(f"  {ROUGE}✗ {msg}{RESET}")
def info(msg): print(f"    {msg}")


# =============================================================================
# DÉCOUVERTE RÉCURSIVE DES CSV
# =============================================================================
def _decouvrir_tous_csvs() -> dict:
    if not DOSSIER_DATA.exists():
        return {}
    return {
        f.stem: f
        for f in sorted(DOSSIER_DATA.rglob("*.csv"))
    }


def _resoudre_chemin_csv(nom: str = None) -> Path:
    tous_csvs = _decouvrir_tous_csvs()

    if nom is None:
        if not tous_csvs:
            return None
        for candidat in ["exportations_madagascar", "exportations"]:
            if candidat in tous_csvs:
                return tous_csvs[candidat]
        return list(tous_csvs.values())[0]

    p = Path(nom)
    if p.is_absolute() and p.exists():
        return p
    if p.exists():
        return p.resolve()
    candidat_racine = RACINE_PROJET / p
    if candidat_racine.exists():
        return candidat_racine

    stem = p.stem
    if stem in tous_csvs:
        return tous_csvs[stem]

    nom_fichier = p.name
    for chemin in tous_csvs.values():
        if chemin.name == nom_fichier:
            return chemin

    for stem_k, chemin_v in tous_csvs.items():
        if nom.lower() in stem_k.lower() or stem_k.lower() in nom.lower():
            return chemin_v

    return None


# =============================================================================
# CHARGEMENT DES CLÉS
# =============================================================================
def charger_cles():
    noms = [f"GEMINI_API_KEY{'_'+str(i) if i > 1 else ''}" for i in range(1, 11)]
    return [os.getenv(n, "").strip() for n in noms if os.getenv(n, "").strip()]


# =============================================================================
# TEST DES CLÉS
# =============================================================================
def tester_toutes_les_cles(cles, model="gemini-2.5-flash"):
    titre("TEST INDIVIDUEL DES CLÉS API")
    info("Envoi d'une requête minimale avec chaque clé...\n")

    resultats = []
    for i, cle in enumerate(cles):
        http_options = genai_types.HttpOptions(timeout=15000)  # 15s en ms
        client = genai.Client(api_key=cle, http_options=http_options)
        print(f"  Clé {i+1} ({cle[:8]}...{cle[-4:]}) : ", end="", flush=True)
        try:
            r = client.models.generate_content(
                model=model, contents="Réponds uniquement par : OK"
            )
            print(f"{VERT}✓ FONCTIONNELLE{RESET}  -  {r.text.strip()[:30]}")
            resultats.append("ok")
        except Exception as e:
            msg = str(e)
            if "403" in msg or "PERMISSION_DENIED" in msg:
                print(f"{ROUGE}✗ PROJET SUSPENDU (403){RESET}")
                resultats.append("suspendu")
            elif "429" in msg or "exhausted" in msg.lower():
                if "day" in msg.lower():
                    print(f"{ROUGE}✗ QUOTA JOURNALIER{RESET}  (reset à minuit)")
                else:
                    print(f"{JAUNE}⚠ QUOTA MINUTE{RESET}  (attendez 60s)")
                resultats.append("quota")
            elif "400" in msg or "invalid" in msg.lower():
                print(f"{ROUGE}✗ CLÉ INVALIDE{RESET}")
                resultats.append("invalide")
            else:
                print(f"{ROUGE}✗ ERREUR{RESET}  {msg[:80]}")
                resultats.append("autre")
        if i < len(cles) - 1:
            time.sleep(1)

    print()
    ok_n = resultats.count("ok")
    sus_n = resultats.count("suspendu")
    print(f"  {'─'*40}")
    ok(f"Fonctionnelles : {ok_n}/{len(cles)}")
    if sus_n > 0:
        warn(f"Projets suspendus (403) : {sus_n} clé(s) - elles seront ignorées automatiquement")
    if ok_n == 0:
        warn("Aucune clé disponible → mode local activé")
    return resultats


# =============================================================================
# APPEL GEMINI - CORRIGÉ POUR google-genai >= 1.0
# =============================================================================

def _appel_sync(cle: str, prompt: str, model: str) -> str:
    """Appel synchrone pour UNE clé avec timeout httpx."""
    http_options = genai_types.HttpOptions(timeout=TIMEOUT_PAR_CLE * 1000)
    client = genai.Client(api_key=cle, http_options=http_options)
    resp = client.models.generate_content(model=model, contents=prompt)
    return resp.text


async def _rotation_async(cles: list, prompt: str, model: str) -> tuple:
    """Rotation asynchrone - non-bloquante pour FastAPI."""
    for i_cle, cle in enumerate(cles):
        info(f"Clé {i_cle+1}/{len(cles)} : {cle[:8]}...{cle[-4:]}")
        try:
            texte = await asyncio.wait_for(
                asyncio.to_thread(_appel_sync, cle, prompt, model),
                timeout=TIMEOUT_PAR_CLE + 5,
            )
            ok(f"Réponse reçue (clé {i_cle+1})")
            return texte, True
        except asyncio.TimeoutError:
            warn(f"Timeout clé {i_cle+1} ({TIMEOUT_PAR_CLE}s) → suivante")
            continue
        except Exception as e:
            msg = str(e)
            if "403" in msg or "PERMISSION_DENIED" in msg:
                warn(f"Clé {i_cle+1} → 403 projet suspendu → skip")
                continue
            elif "429" in msg or "quota" in msg.lower():
                warn(f"Quota clé {i_cle+1} → suivante")
                await asyncio.sleep(0.5)
                continue
            elif "400" in msg or "invalid" in msg.lower():
                warn(f"Clé {i_cle+1} invalide → skip")
                continue
            else:
                warn(f"Erreur clé {i_cle+1} : {msg[:80]}")
                continue

    warn("Toutes les clés ont échoué → fallback local")
    return None, False


def appeler_gemini(cles, prompt, model="gemini-2.5-flash"):
    """Point d'entrée universel - détecte l'event loop automatiquement."""
    if not SDK_DISPONIBLE or not cles:
        return None, False

    try:
        loop = asyncio.get_running_loop()
        # Dans FastAPI : soumettre la coroutine au loop existant
        import concurrent.futures
        future = asyncio.run_coroutine_threadsafe(
            _rotation_async(cles, prompt, model),
            loop
        )
        return future.result(timeout=120)
    except RuntimeError:
        # Mode CLI : créer un event loop
        return asyncio.run(_rotation_async(cles, prompt, model))


# =============================================================================
# NETTOYAGE JSON
# =============================================================================
def nettoyer_json(texte_brut):
    texte = texte_brut.strip()
    if texte.startswith("```json"):
        texte = texte[7:]
        if "```" in texte:
            texte = texte[:texte.rfind("```")]
    elif texte.startswith("```"):
        texte = texte[3:]
        if "```" in texte:
            texte = texte[:texte.rfind("```")]
    return texte.strip()


# =============================================================================
# CALCUL KPI PANDAS - SOURCE DE VÉRITÉ
# =============================================================================
def calculer_kpi_pandas(df):
    # Colonnes de base attendues pour exportations
    col_revenu = None
    for c in ["revenu_total_usd", "valeur_export_million_usd", "valeur_usd", "montant_usd", "revenu"]:
        if c in df.columns:
            col_revenu = c
            break

    if not col_revenu:
        # Fallback : première colonne numérique valide
        for c in df.select_dtypes(include=[np.number]).columns:
            v = df[c].dropna()
            if len(v) > 1 and float(v.std()) > 0:
                col_revenu = c
                break

    if not col_revenu:
        return {"erreur": "Aucune colonne numérique utilisable", "nb_lignes": len(df)}

    serie = df[col_revenu].dropna()
    total_revenu    = float(serie.sum())
    revenu_moyen    = float(serie.mean())
    nb_transactions = len(df)

    result = {
        "total_revenu_usd":          round(total_revenu, 2),
        "revenu_moyen_usd":          round(revenu_moyen, 2),
        "nb_transactions":           nb_transactions,
        "colonne_principale":        col_revenu,
    }

    valeurs = serie.values
    result["percentile_25_usd"]  = round(float(np.percentile(valeurs, 25)), 2)
    result["mediane_usd"]        = round(float(np.percentile(valeurs, 50)), 2)
    result["percentile_75_usd"]  = round(float(np.percentile(valeurs, 75)), 2)
    result["ecart_type_usd"]     = round(float(np.std(valeurs)), 2)
    result["coefficient_variation_pct"] = round(
        float(np.std(valeurs)) / revenu_moyen * 100, 1
    ) if revenu_moyen > 0 else 0

    # Colonnes catégorielles
    for col_nom in ["produit", "categorie", "region", "pays_destination", "transport"]:
        if col_nom in df.columns:
            par = df.groupby(col_nom)[col_revenu].agg(["sum","count","mean"]).round(2).reset_index()
            par.columns = [col_nom, "revenu_total", "nb", "revenu_moyen"]
            par["part_pct"] = (par["revenu_total"] / total_revenu * 100).round(1) if total_revenu else 0
            par = par.sort_values("revenu_total", ascending=False)
            result[f"par_{col_nom}"] = par.to_dict("records")

    result["nb_produits"]  = df["produit"].nunique()  if "produit"          in df.columns else 0
    result["nb_regions"]   = df["region"].nunique()   if "region"           in df.columns else 0
    result["nb_pays"]      = df["pays_destination"].nunique() if "pays_destination" in df.columns else 0

    # Alias pour compatibilité
    result["top5_produits"]   = result.get("par_produit", [])[:5]
    result["par_categorie"]   = result.get("par_categorie", [])
    result["par_region"]      = result.get("par_region", [])
    result["top3_pays"]       = result.get("par_pays_destination", [])[:3]
    result["evolution_annuelle"] = []

    # Evolution temporelle si colonne annee présente
    for col_an in ["annee", "year", "an"]:
        if col_an in df.columns:
            df_an = df[df[col_an] > 0].copy() if pd.api.types.is_numeric_dtype(df[col_an]) else df.copy()
            par_an = df_an.groupby(col_an)[col_revenu].sum().round(2).reset_index().sort_values(col_an)
            result["evolution_annuelle"] = par_an.to_dict("records")
            break

    return result


# =============================================================================
# ANALYSE LOCALE - FALLBACK SANS GEMINI
# =============================================================================
def analyser_en_local(kpi, question_libre=""):
    warn("MODE FALLBACK LOCAL - Analyse générée par Pandas (sans Gemini)")

    cats     = kpi.get("par_categorie", [])
    top5     = kpi.get("top5_produits", [])
    total    = kpi.get("total_revenu_usd", 0)
    mediane  = kpi.get("mediane_usd", 0)
    nb_trans = kpi.get("nb_transactions", 0)
    cv       = kpi.get("coefficient_variation_pct", 0)

    top_cat       = cats[0]["categorie"] if cats else "N/A"
    top_part      = cats[0]["part_pct"]  if cats else 0
    top_prod      = top5[0].get("produit", top5[0].get(list(top5[0].keys())[0], "N/A")) if top5 else "N/A"
    top_prod_part = top5[0]["part_pct"]  if top5 else 0

    resume = (
        f"Le revenu total s'élève à {total:,.0f} USD sur {nb_trans:,} transactions. "
        f"Le secteur {top_cat} domine avec {top_part}% du revenu total. "
        f"Le produit {top_prod} représente {top_prod_part}% des revenus."
    )

    insights = []
    if top5:
        conc = top5[0]["part_pct"] if "part_pct" in top5[0] else 0
        insights.append({
            "titre":   f"Concentration sur {top_prod}",
            "analyse": f"{top_prod} génère {conc}% du revenu total ({total*conc/100:,.0f} USD).",
            "impact":  "fort" if conc > 40 else "moyen"
        })
    if len(cats) >= 2:
        cat_faible = cats[-1]
        insights.append({
            "titre":   f"Potentiel du secteur {cat_faible.get('categorie', '?')}",
            "analyse": f"Secteur à {cat_faible.get('part_pct', 0)}% - potentiel de développement.",
            "impact":  "moyen"
        })
    insights.append({
        "titre":   "Disparité des revenus",
        "analyse": f"CV {cv:.1f}% (médiane {mediane:,.0f} USD vs moyenne {kpi.get('revenu_moyen_usd',0):,.0f} USD).",
        "impact":  "fort" if cv > 150 else "moyen"
    })

    perf_cats = []
    for cat in cats:
        part = cat.get("part_pct", 0)
        ev   = "excellent" if part >= 30 else ("bon" if part >= 10 else ("moyen" if part >= 3 else "faible"))
        perf_cats.append({"categorie": cat.get("categorie", "?"), "evaluation": ev, "commentaire": f"{part}% du total"})

    alertes = []
    if top5 and top5[0].get("part_pct", 0) > 40:
        alertes.append({"type": "risque", "description": f"Dépendance à {top_prod}", "urgence": "haute"})
    if cv > 150:
        alertes.append({"type": "anomalie", "description": f"CV élevé ({cv:.1f}%)", "urgence": "moyenne"})

    score = int(np.clip(min(len(cats)/6*100,100)*0.30 + min(total/100_000_000*100,100)*0.40 + max(0,100-cv)*0.30, 0, 100))

    return {
        "source":                    "fallback_local_pandas",
        "resume_executif":           resume,
        "question_reponse":          f"Analyse Pandas. Relancez avec Gemini disponible.",
        "top3_insights":             insights[:3],
        "performance_par_categorie": perf_cats,
        "alertes":                   alertes,
        "recommandations":           [{"priorite": 1, "action": "Diversifier les secteurs d'export",
                                       "indicateur_cible": "Part secteur dominant", "objectif_chiffre": "< 35%"}],
        "score_global":              score,
        "score_commentaire":         f"Score Pandas : {score}/100",
        "note": "Relancez avec Gemini disponible pour l'interprétation IA."
    }


# =============================================================================
# ANALYSE PRINCIPALE
# =============================================================================
def analyser_avec_gemini(cles, kpi, question_libre=None, model="gemini-2.5-flash", mode="auto"):
    if not question_libre:
        question_libre = "Donne les 3 insights les plus importants sur ces données."

    if mode == "local":
        info("Mode LOCAL forcé")
        return analyser_en_local(kpi, question_libre), "local"

    if not SDK_DISPONIBLE or not cles:
        if mode == "gemini":
            err("SDK ou clés manquants")
            sys.exit(1)
        return analyser_en_local(kpi, question_libre), "local"

    kpi_resume = {k: v for k, v in kpi.items() if k not in ["par_produit"] or True}
    # Limiter la taille
    kpi_court = {}
    for k, v in kpi_resume.items():
        if isinstance(v, list) and len(v) > 8:
            kpi_court[k] = v[:8]
        else:
            kpi_court[k] = v

    prompt = f"""
Tu es un expert analyste économique spécialisé dans le commerce extérieur de Madagascar.

KPI CALCULÉS PAR PANDAS (valeurs exactes - source de vérité) :
{json.dumps(kpi_court, indent=2, ensure_ascii=False, default=str)[:2000]}

QUESTION : {question_libre}

Réponds UNIQUEMENT avec un JSON valide. Pas de texte avant. Pas de balises ```.

{{
  "source": "gemini",
  "resume_executif": "synthèse 2-3 phrases avec chiffres",
  "question_reponse": "réponse directe avec chiffres",
  "top3_insights": [
    {{"titre": "titre", "analyse": "détail avec chiffres", "impact": "fort|moyen|faible"}}
  ],
  "performance_par_categorie": [
    {{"categorie": "nom", "evaluation": "excellent|bon|moyen|faible", "commentaire": "1 phrase"}}
  ],
  "alertes": [
    {{"type": "risque|opportunité|anomalie", "description": "1 phrase", "urgence": "haute|moyenne|basse"}}
  ],
  "recommandations": [
    {{"priorite": 1, "action": "action concrète", "indicateur_cible": "KPI", "objectif_chiffre": "valeur"}}
  ],
  "score_global": 0,
  "score_commentaire": "justification score"
}}
"""

    texte_brut, succes = appeler_gemini(cles, prompt, model=model)

    if not succes:
        if mode == "gemini":
            err("Gemini indisponible → arrêt (--mode gemini)")
            sys.exit(1)
        return analyser_en_local(kpi, question_libre), "local"

    texte_json = nettoyer_json(texte_brut)
    try:
        resultat = json.loads(texte_json)
        resultat["source"] = "gemini"
        return resultat, "gemini"
    except json.JSONDecodeError:
        warn("JSON Gemini invalide → fallback local")
        return analyser_en_local(kpi, question_libre), "local"


# =============================================================================
# VALIDATION
# =============================================================================
def valider_chiffres(kpi_pandas, analyse):
    print(f"\n  {'─'*58}")
    print(f"  {'INDICATEUR':<30} {'VALEUR PANDAS':>16}")
    print(f"  {'─'*58}")
    print(f"  {'Revenu total (USD)':<30} {kpi_pandas.get('total_revenu_usd',0):>16,.0f}  ← référence")
    print(f"  {'Médiane (USD)':<30} {kpi_pandas.get('mediane_usd',0):>16,.0f}  ← référence")
    print(f"  {'Nb transactions':<30} {kpi_pandas.get('nb_transactions',0):>16,}  ← référence")
    print(f"  {'─'*58}")
    source = analyse.get("source", "inconnu")
    if source == "fallback_local_pandas":
        ok("Source Pandas locale : chiffres exacts par définition ✓")
    else:
        ok("Source Gemini : vérifiez les chiffres dans l'analyse")


# =============================================================================
# AFFICHAGE
# =============================================================================
def afficher_analyse(kpi, analyse, source):
    badge = f"{VERT}[GEMINI]{RESET}" if source == "gemini" else f"{CYAN}[LOCAL PANDAS]{RESET}"

    print(f"\n{BLEU}{GRAS}{'═'*60}")
    print(f"  ANALYSE {badge}")
    print(f"{'═'*60}{RESET}")

    print(f"\n{GRAS}📋 RÉSUMÉ EXÉCUTIF{RESET}")
    print(f"  {analyse.get('resume_executif', 'N/A')}")

    score = analyse.get("score_global", 0)
    couleur_score = VERT if score >= 70 else (JAUNE if score >= 50 else ROUGE)
    print(f"\n{GRAS}🎯 SCORE GLOBAL{RESET}")
    print(f"  {couleur_score}{score}/100{RESET}  - {analyse.get('score_commentaire', '')}")

    insights = analyse.get("top3_insights", [])
    if insights:
        print(f"\n{GRAS}💡 TOP INSIGHTS{RESET}")
        for i, ins in enumerate(insights[:3], 1):
            impact = ins.get("impact", "")
            coul = VERT if impact == "fort" else (JAUNE if impact == "moyen" else RESET)
            print(f"\n  {i}. {GRAS}{ins.get('titre','')}{RESET}  [{coul}{impact}{RESET}]")
            print(f"     {ins.get('analyse','')}")

    recs = analyse.get("recommandations", [])
    if recs:
        print(f"\n{GRAS}📌 RECOMMANDATIONS{RESET}")
        for r in sorted(recs, key=lambda x: x.get("priorite", 99)):
            print(f"\n  {r.get('priorite','?')}. {GRAS}{r.get('action','')}{RESET}")
            print(f"     Objectif : {VERT}{r.get('objectif_chiffre','')}{RESET}")


# =============================================================================
# SAUVEGARDE HORODATÉE
# =============================================================================
def sauvegarder_avec_historique(chemin_csv, model_gemini, mode,
                                 source_utilisee, question, kpi, analyse):
    os.makedirs(str(DOSSIER_EXPORTS), exist_ok=True)

    maintenant      = datetime.now()
    timestamp_iso   = maintenant.isoformat(timespec="seconds")
    timestamp_fich  = maintenant.strftime("%Y%m%d_%H%M%S")
    timestamp_lisib = maintenant.strftime("%d/%m/%Y à %H:%M:%S")

    entree = {
        "timestamp":      timestamp_iso,
        "date_lisible":   timestamp_lisib,
        "question":       question,
        "modele":         model_gemini,
        "mode":           mode,
        "source_analyse": source_utilisee,
        "source_csv":     str(chemin_csv),
        "kpi_pandas":     kpi,
        "analyse":        analyse,
    }

    fich_ind = DOSSIER_EXPORTS / f"S2_analyse_{timestamp_fich}.json"
    with open(str(fich_ind), "w", encoding="utf-8") as f:
        json.dump(entree, f, indent=2, ensure_ascii=False, default=str)
    ok(f"Fichier individuel  → {fich_ind.name}")

    fich_hist = DOSSIER_EXPORTS / "S2_historique.json"
    historique = []
    if fich_hist.exists():
        try:
            with open(str(fich_hist), "r", encoding="utf-8") as f:
                historique = json.load(f)
            if not isinstance(historique, list):
                historique = []
        except Exception:
            historique = []

    historique.append(entree)
    with open(str(fich_hist), "w", encoding="utf-8") as f:
        json.dump(historique, f, indent=2, ensure_ascii=False, default=str)
    ok(f"Historique JSON     → {fich_hist.name}  ({len(historique)} question(s))")

    fich_txt = DOSSIER_EXPORTS / "S2_historique.txt"
    with open(str(fich_txt), "a", encoding="utf-8") as f:
        f.write(f"\n{'═'*60}\n")
        f.write(f"DATE     : {timestamp_lisib}\n")
        f.write(f"QUESTION : {question}\n")
        f.write(f"SOURCE   : {source_utilisee.upper()} | MODÈLE : {model_gemini}\n")
        f.write(f"{'─'*60}\n\n")
        f.write(f"RÉSUMÉ : {analyse.get('resume_executif', '')}\n\n")
        f.write(f"SCORE : {analyse.get('score_global', 0)}/100\n")
        f.write(f"{'═'*60}\n")

    return fich_ind, fich_hist, fich_txt


def afficher_historique():
    fich_hist = DOSSIER_EXPORTS / "S2_historique.json"
    if not fich_hist.exists():
        warn("Aucun historique trouvé.")
        return

    with open(str(fich_hist), "r", encoding="utf-8") as f:
        historique = json.load(f)

    print(f"\n{BLEU}{GRAS}{'='*60}{RESET}")
    print(f"{BLEU}{GRAS}  HISTORIQUE - {len(historique)} entrée(s){RESET}")
    print(f"{BLEU}{GRAS}{'='*60}{RESET}\n")

    for i, entree in enumerate(historique, 1):
        date     = entree.get("date_lisible", "?")
        question = entree.get("question", "?")
        source   = entree.get("source_analyse", "?")
        score    = entree.get("analyse", {}).get("score_global", "?")
        couleur  = VERT if source == "gemini" else CYAN
        print(f"  {GRAS}#{i:02d}{RESET}  {JAUNE}{date}{RESET}")
        print(f"       Question : {question}")
        print(f"       Source   : {couleur}{source.upper()}{RESET}  |  Score : {score}/100")
        print()


# =============================================================================
# MAIN CLI
# =============================================================================
parser = argparse.ArgumentParser(description="Section 2 - Fix Timeout + Async-Safe")
parser.add_argument("--input",      "-i", type=str, default=None)
parser.add_argument("--question",   "-q", type=str, default=None)
parser.add_argument("--model",            type=str, default=None)
parser.add_argument("--mode",             type=str, default="auto", choices=["auto","gemini","local"])
parser.add_argument("--no_validation",    action="store_true")
parser.add_argument("--test_cles",        action="store_true")
parser.add_argument("--historique",       action="store_true")
args = parser.parse_args()


def main():
    print(f"\n{BLEU}{GRAS}{'='*60}")
    print(f"  SECTION 2 - ANALYSE GEMINI  (v6 - Fix Timeout)")
    print(f"  SDK : google-genai >= 1.0  |  HttpOptions timeout")
    print(f"{'='*60}{RESET}")

    if args.historique:
        afficher_historique()
        sys.exit(0)

    titre("ÉTAPE 0 - Chargement des clés API")
    cles = charger_cles()
    if cles:
        ok(f"{len(cles)} clé(s) chargée(s)")
    else:
        warn("Aucune clé trouvée - mode local sera utilisé")

    if args.test_cles:
        if not SDK_DISPONIBLE or not cles:
            err("SDK ou clés manquants")
            sys.exit(1)
        model_test = args.model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        tester_toutes_les_cles(cles, model=model_test)
        sys.exit(0)

    titre("ÉTAPE 0b - Découverte des CSV disponibles")
    tous_csvs = _decouvrir_tous_csvs()
    if not tous_csvs:
        err(f"Aucun CSV trouvé dans {DOSSIER_DATA}")
        err("Lancez : python data_cleaner/S1_nettoyage.py")
        sys.exit(1)

    ok(f"{len(tous_csvs)} CSV trouvé(s)")

    chemin_csv = _resoudre_chemin_csv(args.input)
    if chemin_csv is None:
        err(f"CSV introuvable : {args.input}")
        sys.exit(1)
    ok(f"CSV sélectionné : {chemin_csv.relative_to(RACINE_PROJET)}")

    model_gemini = args.model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    question     = args.question or "Quels sont les secteurs et produits les plus performants ?"
    mode = args.mode

    titre("ÉTAPE 1 - Chargement du CSV")
    df = pd.read_csv(str(chemin_csv))
    # Normaliser les noms de colonnes
    df.columns = (df.columns.str.strip().str.lower()
                  .str.replace(r'\s+', '_', regex=True)
                  .str.replace(r'[^\w]', '_', regex=True))
    ok(f"{len(df)} lignes × {df.shape[1]} colonnes")

    titre("ÉTAPE 2 - Calcul des KPI (Pandas + NumPy)")
    kpi = calculer_kpi_pandas(df)
    if "erreur" in kpi:
        err(kpi["erreur"])
        sys.exit(1)

    ok(f"Revenu total     : {kpi.get('total_revenu_usd',0):>15,.0f} USD")
    ok(f"Nb transactions  : {kpi.get('nb_transactions',0):>15,}")
    ok(f"Médiane (USD)    : {kpi.get('mediane_usd',0):>15,.0f}")
    ok(f"Coeff. variation : {kpi.get('coefficient_variation_pct',0):>14.1f}%")

    titre(f"ÉTAPE 3 - Analyse  [mode={mode}]")
    analyse, source_utilisee = analyser_avec_gemini(
        cles, kpi, question_libre=question, model=model_gemini, mode=mode
    )
    badge = "Gemini" if source_utilisee == "gemini" else "Pandas local"
    ok(f"Analyse générée par : {GRAS}{badge}{RESET}")

    if not args.no_validation:
        titre("ÉTAPE 4 - Validation des chiffres")
        valider_chiffres(kpi, analyse)

    titre(f"ÉTAPE 5 - Résultats  [{badge}]")
    afficher_analyse(kpi, analyse, source_utilisee)

    titre("ÉTAPE 6 - Sauvegarde dans exports/")
    fich_ind, fich_hist, fich_txt = sauvegarder_avec_historique(
        chemin_csv, model_gemini, mode, source_utilisee, question, kpi, analyse
    )

    with open(str(fich_hist), "r", encoding="utf-8") as f:
        total_questions = len(json.load(f))

    print(f"\n{VERT}{GRAS}{'='*60}")
    print(f"  ✓ SECTION 2 TERMINÉE  [{badge}]")
    print(f"  {total_questions} question(s) dans l'historique")
    print(f"{'='*60}{RESET}\n")

    return {"kpi_pandas": kpi, "analyse": analyse, "source": source_utilisee}


if __name__ == "__main__":
    main()