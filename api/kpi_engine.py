# =============================================================================
# api/kpi_engine.py  -  v6  (Fix _est_temporelle STRICT + priorité table JOINTE)
#
# CORRECTION v6 - FIX "ANNEE 1970" :
#   _est_temporelle() remplacée par version STRICTE qui évite les faux positifs :
#   - IDs séquentiels 1..N détectés comme "mois" (1-12) → FAUX POSITIF corrigé
#   - Colonnes numériques avec plage > 200 → JAMAIS temporelles
#   - n_unique > 200 → JAMAIS une date
#   - Séquences consécutives courtes (1,2,3,4,5) → ID, pas des années
#   Ces valeurs étaient envoyées à Plotly qui les interprétait comme
#   timestamps Unix (epoch 0 = 01/01/1970).
#
# PHILOSOPHIE :
#   1. Gemini détecte le domaine et établit le plan KPI
#   2. Pandas + NumPy calculent les KPI avec précision
#   3. Gemini interprète les KPI dans le contexte
#
# TABLE JOINTE - PRIORITÉ MAXIMALE :
#   Si un fichier <stem>_JOINTE.csv existe dans mapping_tables/,
#   c'est ce fichier qui est utilisé comme dataset principal.
#   La table jointe contient déjà tous les libellés des dimensions,
#   sans les FKs techniques, prête pour les graphiques et l'IA.
#
# DÉTECTION DES COLONNES :
#   - Colonnes temporelles (années, mois) → exclues des valeurs KPI
#   - Colonnes ID techniques → exclues des axes de graphiques
#   - Colonnes contact (email, tel) → exclues des graphiques
#   - Colonnes valeur réelle → utilisées pour KPI
#   - Colonnes entité (libellés) → utilisées pour axes
#
# KPI UNIVERSELS calculés :
#   - Totaux, moyennes, médianes, percentiles
#   - Distributions par catégorie
#   - Évolution temporelle
#   - Score de performance composite (0-100)
#   - Ratios KPI métier selon le domaine
# =============================================================================

# =============================================================================

import os
import sys
import re
import json
import time
import asyncio
from pathlib import Path
from typing import Optional

import pandas as pd
import numpy as np
from dotenv import load_dotenv

RACINE_PROJET = Path(__file__).resolve().parent.parent
load_dotenv(RACINE_PROJET / ".env")

try:
    from google import genai
    from google.genai import types as genai_types
    SDK_DISPONIBLE = True
except ImportError:
    SDK_DISPONIBLE = False

# =============================================================================
# CONFIGURATION
# =============================================================================
TIMEOUT_PAR_CLE = int(os.getenv("GEMINI_TIMEOUT", "60"))
MODEL_DEFAULT    = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

# =============================================================================
# CHARGEMENT DES CLÉS API
# =============================================================================
def charger_cles() -> list:
    noms = [f"GEMINI_API_KEY{'_'+str(i) if i > 1 else ''}" for i in range(1, 11)]
    return [os.getenv(n, "").strip() for n in noms if os.getenv(n, "").strip()]


# =============================================================================
# DÉTECTION DES TYPES DE COLONNES - VERSION STRICTE v6
# =============================================================================

# Mots-clés temporels EXPLICITES - uniquement ces patterns déclenchent la détection
_RE_TEMPOREL_STRICT = re.compile(
    r"(^annee[_\s]|[_\s]annee$|^annee$"
    r"|^mois[_\s]|[_\s]mois$|^mois$"
    r"|^jour[_\s]|[_\s]jour$|^jour$"
    r"|^year[_\s]|[_\s]year$|^year$"
    r"|^month[_\s]|[_\s]month$|^month$"
    r"|^day[_\s]|[_\s]day$|^day$"
    r"|^date[_\s]|[_\s]date$|^date$"
    r"|^trimestre|^quarter|^semestre"
    r"|^periode[_\s]|^period[_\s]"
    r"|timestamp|annee_inscription|annee_naissance"
    r"|annee_academique|annee_scolaire|mois_date)",
    re.IGNORECASE,
)

_RE_ID = re.compile(
    r"(^id[_\s]?$|[_\s]?id$|.*_id$|.*_code$"
    r"|^code[_\s]?$|^num[_\s]?$|^numero$|^matricule$|^uuid$|^pk$|^fk$)",
    re.IGNORECASE,
)

_KEYWORDS_CONTACT = [
    "telephone", "tel", "phone", "mobile", "portable", "email", "mail",
    "adresse", "address", "rue", "ville", "commune", "cp", "postal", "fax",
]

_KEYWORDS_VALEUR = [
    "montant", "valeur", "total", "chiffre", "ca", "revenu", "recette",
    "budget", "cout", "prix", "salaire", "score", "note", "taux",
    "pct", "percent", "ratio", "credits", "credit", "ects", "volume",
    "quantite", "qte", "effectif", "population", "consultations",
    "export", "import", "marge", "benefice", "ventes", "production",
    "rendement", "usd", "ariary", "eur", "million", "milliard",
    "note_finale", "note_moyenne", "mention_num",
]

_KEYWORDS_ENTITE = [
    "nom", "name", "libelle", "categorie", "type", "classe", "region",
    "district", "province", "secteur", "domaine", "filiere", "matiere",
    "cours", "produit", "service", "departement", "specialite", "niveau",
    "grade", "poste", "statut", "genre", "sexe", "pays", "entreprise",
]


def _est_temporelle(col: str, serie=None) -> bool:
    """
    VERSION STRICTE v6 - Évite les faux positifs sur IDs séquentiels.

    Un ID comme 1..10 couvre la plage des mois (1-12) mais N'EST PAS une date.
    Un ID comme 1..10000 couvre les années 1900-2100 mais N'EST PAS une date.

    RÈGLES :
    1. Mot-clé explicite dans le nom → temporelle
    2. Numérique SANS mot-clé :
       - n_unique > 200 → JAMAIS une date (trop de valeurs distinctes)
       - plage > 200 → JAMAIS une date (trop large pour années/mois)
       - Séquence consécutive courte (1,2,3..N avec N <= 15) → ID, pas date
       - 1900 <= min <= max <= 2100 ET n_unique <= 130 → années valides
       - 1 <= min <= max <= 12 ET n_unique <= 12 MAIS n_unique >= 6 → mois valides
         (si n_unique < 6, trop peu de valeurs distinctes = probablement ID de catégorie)
    """
    col_l = col.lower().strip()

    # Règle 1 : mot-clé temporel explicite → toujours temporelle
    if _RE_TEMPOREL_STRICT.search(col_l):
        return True

    # Règle 2 : vérification numérique STRICTE
    if serie is not None and pd.api.types.is_numeric_dtype(serie):
        v = serie.dropna()
        if len(v) == 0:
            return False

        mn  = float(v.min())
        mx  = float(v.max())
        nu  = int(v.nunique())

        # FIX CRITIQUE 1 : trop de valeurs uniques → ID, jamais une date
        if nu > 200:
            return False

        # FIX CRITIQUE 2 : plage trop large pour être des années ou mois
        if (mx - mn) > 200:
            return False

        # FIX CRITIQUE 3 : séquence consécutive → ID
        if nu <= 15:
            try:
                sv = sorted(v.unique())
                diffs = [sv[i+1] - sv[i] for i in range(len(sv) - 1)]
                if all(d == 1 for d in diffs):
                    return False  # 1,2,3,4,5... → ID séquentiel, pas une date
            except Exception:
                pass

        # Années valides : 1900 ≤ min ≤ max ≤ 2100, ≤ 130 valeurs uniques
        if 1900 <= mn and mx <= 2100 and nu <= 130:
            return True

        # Mois valides : 1 ≤ min ≤ max ≤ 12, entre 6 et 12 valeurs uniques
        # (moins de 6 valeurs = probablement une catégorie binaire ou ID court)
        if 1 <= mn and mx <= 12 and 6 <= nu <= 12:
            return True

    return False


def _est_id(col: str, serie=None) -> bool:
    col_l = col.lower().strip()
    if _RE_ID.match(col_l):
        return True
    if serie is not None and pd.api.types.is_numeric_dtype(serie):
        v = serie.dropna()
        n_u, n_t = v.nunique(), len(v)
        if n_t > 10 and (n_u / n_t) > 0.95:
            try:
                sv = sorted(v.unique())
                diffs = [sv[i+1]-sv[i] for i in range(min(len(sv)-1, 15))]
                if all(d == 1 for d in diffs):
                    return True
            except Exception:
                pass
    return False


def _est_contact(col: str) -> bool:
    return any(kw in col.lower() for kw in _KEYWORDS_CONTACT)


def _est_valeur_reelle(col: str, serie: pd.Series) -> bool:
    if not pd.api.types.is_numeric_dtype(serie):
        return False
    # FIX : utiliser _est_temporelle STRICTE
    if _est_temporelle(col, serie):
        return False
    if _est_contact(col):
        return False
    if _est_id(col, serie):
        return False
    v = serie.dropna()
    if len(v) < 2 or float(v.std()) == 0:
        return False
    return True


def _est_entite(col: str, serie: pd.Series, max_u: int = 80) -> bool:
    if not (serie.dtype == "object" or str(serie.dtype).startswith("string")):
        return False
    if _RE_ID.match(col.lower().strip()):
        return False
    if _est_contact(col):
        return False
    n_u, n_t = serie.nunique(), len(serie.dropna())
    if n_u < 2 or n_u > max_u:
        return False
    if n_t > 10 and (n_u / n_t) > 0.85:
        return False
    return True


# =============================================================================
# APPEL GEMINI (avec rotation des clés)
# =============================================================================

def _appel_sync_une_cle(cle: str, prompt: str, model: str) -> str:
    http_options = genai_types.HttpOptions(timeout=TIMEOUT_PAR_CLE * 1000)
    client = genai.Client(api_key=cle, http_options=http_options)
    resp   = client.models.generate_content(model=model, contents=prompt)
    return resp.text


def appeler_gemini(cles: list, prompt: str, model: str = None) -> tuple:
    """
    Rotation synchrone des clés Gemini.
    Retourne (texte, True) si succès, (None, False) sinon.
    Compatible avec asyncio.to_thread() depuis FastAPI.
    """
    if not SDK_DISPONIBLE or not cles:
        return None, False

    model = model or MODEL_DEFAULT

    for i_cle, cle in enumerate(cles):
        try:
            texte = _appel_sync_une_cle(cle, prompt, model)
            return texte, True
        except Exception as e:
            msg = str(e)
            if "403" in msg or "PERMISSION_DENIED" in msg:
                continue
            elif "429" in msg or "quota" in msg.lower():
                time.sleep(1)
                continue
            elif "400" in msg or "invalid" in msg.lower():
                continue
            else:
                continue

    return None, False


def _nettoyer_json(texte: str) -> str:
    texte = texte.strip()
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
# DÉTECTION DU DOMAINE ET PLAN KPI (Gemini-First)
# =============================================================================

_PLANS_LOCAUX = {
    "exportations": {
        "domaine": "exportations",
        "domaine_label": "Exportations Madagascar",
        "type_table": "standalone",
        "col_valeur_principale": None,
        "col_entite_principale": None,
        "col_categorie": None,
        "col_date": None,
        "unite_valeur": "M$",
        "contexte_interpretation": "Commerce extérieur de Madagascar",
        "note_methodologique": "Dataset d'exportations malgaches",
    },
    "sante": {
        "domaine": "sante",
        "domaine_label": "Santé Publique",
        "type_table": "standalone",
        "col_valeur_principale": None,
        "col_entite_principale": None,
        "col_categorie": None,
        "col_date": None,
        "unite_valeur": "",
        "contexte_interpretation": "Santé publique à Madagascar",
        "note_methodologique": "Indicateurs de santé par district",
    },
    "education": {
        "domaine": "education",
        "domaine_label": "Éducation",
        "type_table": "standalone",
        "col_valeur_principale": None,
        "col_entite_principale": None,
        "col_categorie": None,
        "col_date": None,
        "unite_valeur": "",
        "contexte_interpretation": "Éducation à Madagascar",
        "note_methodologique": "Indicateurs scolaires par région",
    },
}


def _detecter_plan_local(df: pd.DataFrame) -> dict:
    """Plan KPI détecté localement sans Gemini (fallback)."""

    # FIX : utiliser _est_temporelle STRICTE pour éviter faux positifs
    cols_id   = [c for c in df.columns if _est_id(c, df[c])]
    cols_val  = [c for c in df.select_dtypes(include=[np.number]).columns
                 if _est_valeur_reelle(c, df[c])]
    cols_ent  = [c for c in df.select_dtypes(include=["object"]).columns
                 if _est_entite(c, df[c])]
    cols_temp = [
        c for c in df.columns
        if _est_temporelle(c, df[c] if pd.api.types.is_numeric_dtype(df[c]) else None)
    ]

    nb_fk_exclues = len([c for c in cols_id if any(
        re.match(r'^id_', c.lower()) and c.lower() not in [f.lower() for f in df.columns[:1]]
    )])
    type_table = "fait" if nb_fk_exclues >= 2 else "standalone"

    col_val = None
    for kw in ["montant", "valeur", "total", "revenu", "export", "ca", "note", "score", "credits"]:
        for c in cols_val:
            if kw in c.lower():
                col_val = c
                break
        if col_val:
            break
    if not col_val and cols_val:
        col_val = cols_val[0]

    col_ent = None
    for kw in ["nom", "name", "libelle", "categorie", "produit", "region", "district", "cours", "filiere"]:
        for c in cols_ent:
            if kw in c.lower():
                col_ent = c
                break
        if col_ent:
            break
    if not col_ent and cols_ent:
        col_ent = cols_ent[0]

    col_cat = None
    for c in cols_ent:
        if c != col_ent and df[c].nunique() <= 20:
            col_cat = c
            break

    col_date = cols_temp[0] if cols_temp else None

    unite = ""
    if col_val:
        cv = col_val.lower()
        if "usd" in cv or "dollar" in cv:
            unite = "USD"
        elif "ariary" in cv or "_ar" in cv:
            unite = "Ar"
        elif "million" in cv:
            unite = "M"
        elif "pct" in cv or "percent" in cv or "taux" in cv:
            unite = "%"

    colonnes_fk = [c for c in cols_id if any(
        re.match(r'^id_', c.lower()) or c.lower().endswith('_id')
        for _ in [1]
    )]

    return {
        "domaine": "auto_detecte",
        "domaine_label": "Données",
        "type_table": type_table,
        "col_valeur_principale": col_val,
        "col_entite_principale": col_ent,
        "col_categorie": col_cat,
        "col_date": col_date,
        "unite_valeur": unite,
        "colonnes_fk": colonnes_fk,
        "contexte_interpretation": "Madagascar",
        "note_methodologique": f"Dataset auto-détecté. {len(df)} lignes × {len(df.columns)} colonnes.",
    }


def detecter_domaine_et_plan(
    df: pd.DataFrame,
    cles: list,
    model: str = None,
    mode: str = "auto"
) -> tuple:
    """
    Détecte le domaine et établit le plan KPI.
    Retourne (plan_dict, source) où source = "gemini" | "local"
    """
    model = model or MODEL_DEFAULT

    if mode == "local" or not cles or not SDK_DISPONIBLE:
        return _detecter_plan_local(df), "local"

    cols_info = {}
    for col in df.columns[:20]:
        s = df[col]
        if pd.api.types.is_numeric_dtype(s):
            v = s.dropna()
            # FIX : utiliser _est_temporelle STRICTE
            is_temp = _est_temporelle(col, s)
            is_id   = _est_id(col, s)
            is_val  = _est_valeur_reelle(col, s)
            cols_info[col] = {
                "dtype": "numérique",
                "min": round(float(v.min()), 2) if len(v) else None,
                "max": round(float(v.max()), 2) if len(v) else None,
                "n_unique": int(s.nunique()),
                "flags": (
                    ["temporelle"] if is_temp else
                    ["id"] if is_id else
                    ["valeur_kpi"] if is_val else []
                )
            }
        else:
            exemples = s.dropna().head(4).tolist()
            cols_info[col] = {
                "dtype": "texte",
                "n_unique": int(s.nunique()),
                "exemples": [str(e) for e in exemples],
                "flags": (
                    ["id"] if _est_id(col, None) else
                    ["entite"] if _est_entite(col, s) else
                    ["contact"] if _est_contact(col) else []
                )
            }

    prompt = f"""
Tu analyses un dataset pour Madagascar.

Dataset : {len(df)} lignes × {len(df.columns)} colonnes
Colonnes (description) :
{json.dumps(cols_info, indent=2, ensure_ascii=False)[:3000]}

IMPORTANT : Les colonnes marquées "id" ou "temporelle" ne doivent PAS être
utilisées comme col_valeur_principale ou col_date sauf si leur nom contient
explicitement "annee", "mois", "date", "year", "month".

Réponds UNIQUEMENT avec un JSON valide. Pas de texte avant. Pas de ```.

{{
  "domaine": "exportations|sante|education|universite|gestion|inscriptions|agriculture|autre",
  "domaine_label": "nom lisible du domaine en français",
  "type_table": "fait|dimension|standalone",
  "col_valeur_principale": "nom exact de la colonne principale à mesurer (null si table de fait sans valeur)",
  "col_entite_principale": "nom exact de la colonne des entités/libellés (produit, région, cours, etc.)",
  "col_categorie": "nom exact d'une colonne de catégorie secondaire (null si inexistante)",
  "col_date": "nom exact d'une colonne temporelle pour l'évolution - UNIQUEMENT si le nom contient annee/mois/date/year (null sinon)",
  "unite_valeur": "USD|Ar|M$|%|'' selon la colonne principale",
  "colonnes_fk": ["col1", "col2"],
  "contexte_interpretation": "contexte spécifique Madagascar pour interpréter les résultats",
  "note_methodologique": "note sur la méthode de calcul"
}}
"""

    texte, succes = appeler_gemini(cles, prompt, model=model)

    if not succes or not texte:
        return _detecter_plan_local(df), "local"

    try:
        plan = json.loads(_nettoyer_json(texte))
        # Valider que les colonnes existent
        for champ in ["col_valeur_principale", "col_entite_principale", "col_categorie", "col_date"]:
            if plan.get(champ) and plan[champ] not in df.columns:
                plan[champ] = None

        # FIX SUPPLÉMENTAIRE : si col_date est assignée mais n'est pas vraiment temporelle → annuler
        col_date_proposee = plan.get("col_date")
        if col_date_proposee and col_date_proposee in df.columns:
            serie_date = df[col_date_proposee]
            if not _est_temporelle(col_date_proposee, serie_date if pd.api.types.is_numeric_dtype(serie_date) else None):
                plan["col_date"] = None

        # FIX : si col_valeur_principale est temporelle ou ID → annuler
        col_val_proposee = plan.get("col_valeur_principale")
        if col_val_proposee and col_val_proposee in df.columns:
            serie_val = df[col_val_proposee]
            if _est_temporelle(col_val_proposee, serie_val) or _est_id(col_val_proposee, serie_val):
                plan["col_valeur_principale"] = None
                # Chercher une vraie colonne valeur
                for c in df.select_dtypes(include=[np.number]).columns:
                    if _est_valeur_reelle(c, df[c]):
                        plan["col_valeur_principale"] = c
                        break

        return plan, "gemini"
    except (json.JSONDecodeError, Exception):
        return _detecter_plan_local(df), "local"


# =============================================================================
# CALCUL KPI UNIVERSEL (Pandas + NumPy - source de vérité)
# =============================================================================

def calculer_kpi_universel(df: pd.DataFrame, plan: dict) -> dict:
    return executer_plan_kpi(df, plan)


def executer_plan_kpi(df: pd.DataFrame, plan: dict) -> dict:
    """Exécute le plan KPI sur le DataFrame."""

    col_val    = plan.get("col_valeur_principale")
    col_ent    = plan.get("col_entite_principale")
    col_cat    = plan.get("col_categorie")
    col_date   = plan.get("col_date")
    type_table = plan.get("type_table", "standalone")
    unite      = plan.get("unite_valeur", "")
    domaine    = plan.get("domaine", "auto")

    kpi = {
        "nb_enregistrements":  len(df),
        "nb_colonnes":         len(df.columns),
        "type_table":          type_table,
        "unite":               unite,
    }

    # ── KPI sur la colonne valeur principale ──────────────────────────────────
    if col_val and col_val in df.columns:
        serie = df[col_val].dropna()
        if len(serie) > 0 and pd.api.types.is_numeric_dtype(serie):
            total = float(serie.sum())
            valeurs = serie.values

            kpi[f"total_{col_val}"]               = round(total, 2)
            kpi[f"moyenne_{col_val}"]              = round(float(serie.mean()), 2)
            kpi[f"mediane_{col_val}"]              = round(float(np.percentile(valeurs, 50)), 2)
            kpi[f"percentile_25_{col_val}"]        = round(float(np.percentile(valeurs, 25)), 2)
            kpi[f"percentile_75_{col_val}"]        = round(float(np.percentile(valeurs, 75)), 2)
            kpi["ecart_type"]                      = round(float(np.std(valeurs)), 2)
            kpi["coefficient_variation_pct"]       = round(
                float(np.std(valeurs)) / float(serie.mean()) * 100, 1
            ) if serie.mean() > 0 else 0

            if col_ent and col_ent in df.columns:
                par_ent = df.groupby(col_ent)[col_val].sum().reset_index()
                par_ent = par_ent.sort_values(col_val, ascending=False)
                par_ent["part_pct"] = np.clip(
                    par_ent[col_val] / total * 100 if total else 0, 0, 100
                ).round(1)
                kpi[f"par_{col_ent}"] = par_ent.head(20).to_dict("records")
                kpi["top5"] = par_ent.head(5).to_dict("records")

            if col_cat and col_cat in df.columns:
                par_cat = df.groupby(col_cat)[col_val].agg(["sum", "count", "mean"]).reset_index()
                par_cat.columns = [col_cat, "total", "nb", "moyenne"]
                par_cat["part_pct"] = np.clip(
                    par_cat["total"] / total * 100 if total else 0, 0, 100
                ).round(1)
                par_cat = par_cat.sort_values("total", ascending=False)
                kpi[f"par_{col_cat}"] = par_cat.to_dict("records")

            # Évolution temporelle - UNIQUEMENT si col_date est une vraie colonne temporelle
            if col_date and col_date in df.columns:
                serie_d = df[col_date]
                # Double vérification avec _est_temporelle STRICTE
                if _est_temporelle(col_date, serie_d if pd.api.types.is_numeric_dtype(serie_d) else None):
                    df_evo = df[df[col_date] > 0].copy() if pd.api.types.is_numeric_dtype(df[col_date]) else df.copy()
                    par_date = df_evo.groupby(col_date)[col_val].sum().reset_index()
                    par_date = par_date.sort_values(col_date)
                    par_date.columns = ["periode", "valeur"]
                    kpi["evolution_temporelle"] = par_date.to_dict("records")
                # Si col_date n'est pas vraiment temporelle → pas d'évolution (évite 1970)

    # ── KPI pour tables de fait (COUNT par dimension) ─────────────────────────
    if type_table == "fait" or (not col_val):
        cols_ent_disponibles = [
            c for c in df.select_dtypes(include=["object"]).columns
            if _est_entite(c, df[c]) and not _est_id(c, None)
        ]

        distributions = {}
        for col in cols_ent_disponibles[:5]:
            vc = df[col].value_counts().head(20)
            distributions[col] = [
                {col: k, "count": int(v), "pct": round(v / len(df) * 100, 1)}
                for k, v in vc.items()
            ]
        kpi["distributions"] = distributions

        # Évolution temporelle par count - UNIQUEMENT si vraie colonne temporelle
        if col_date and col_date in df.columns:
            serie_d = df[col_date]
            if _est_temporelle(col_date, serie_d if pd.api.types.is_numeric_dtype(serie_d) else None):
                par_date = df.groupby(col_date).size().reset_index(name="count")
                par_date = par_date.sort_values(col_date)
                par_date.columns = ["periode", "count"]
                kpi["evolution_temporelle"] = par_date.to_dict("records")

    # ── KPI numériques de toutes les colonnes valeur ───────────────────────────
    cols_val_toutes = [
        c for c in df.select_dtypes(include=[np.number]).columns
        if _est_valeur_reelle(c, df[c])
    ]

    kpi_ratios = []
    for col in cols_val_toutes[:8]:
        if col == col_val:
            continue
        v = df[col].dropna()
        if len(v) < 2:
            continue
        kpi_ratios.append({
            "nom":      col,
            "label":    col.replace("_", " ").title(),
            "moyenne":  round(float(v.mean()), 2),
            "mediane":  round(float(np.percentile(v.values, 50)), 2),
            "min":      round(float(v.min()), 2),
            "max":      round(float(v.max()), 2),
            "unite":    "%" if any(kw in col.lower() for kw in ["taux", "pct", "percent"]) else "",
        })

    if kpi_ratios:
        kpi["kpi_ratios"] = kpi_ratios

    kpi["score_global"] = _calculer_score_global(df, plan, kpi)

    return kpi


def _calculer_score_global(df: pd.DataFrame, plan: dict, kpi: dict) -> int:
    scores = []

    col_val = plan.get("col_valeur_principale")
    cv = kpi.get("coefficient_variation_pct", 0)

    if cv > 0:
        score_homogeneite = max(0, 100 - min(cv, 100))
        scores.append(score_homogeneite * 0.3)

    if col_val and f"total_{col_val}" in kpi:
        total = kpi.get(f"total_{col_val}", 0)
        if total > 0:
            scores.append(min(100, total / 1000000 * 100) * 0.4)

    nb_vides = int(df.isnull().sum().sum())
    nb_total_cells = len(df) * len(df.columns)
    if nb_total_cells > 0:
        completude = max(0, 100 - (nb_vides / nb_total_cells * 100))
        scores.append(completude * 0.3)

    if not scores:
        return 50

    return int(np.clip(sum(scores), 0, 100))


# =============================================================================
# INTERPRÉTATION GEMINI (après calcul Pandas)
# =============================================================================

def interpreter_kpi(
    kpi: dict,
    plan: dict,
    cles: list,
    model: str = None,
    mode: str = "auto"
) -> tuple:
    model = model or MODEL_DEFAULT

    if mode == "local" or not cles:
        return _interpreter_local(kpi, plan), "local"

    kpi_compact = {}
    for k, v in kpi.items():
        if isinstance(v, list) and len(v) > 5:
            kpi_compact[k] = v[:5]
        elif isinstance(v, float) and (pd.isna(v) or v == float('inf')):
            kpi_compact[k] = None
        else:
            kpi_compact[k] = v

    prompt = f"""
Tu es un expert analyste - domaine : {plan.get('domaine_label', '?')}
Contexte : {plan.get('contexte_interpretation', 'Madagascar')}

KPI calculés par Pandas (source de vérité) :
{json.dumps(kpi_compact, indent=2, ensure_ascii=False, default=str)[:2500]}

Type de table : {plan.get('type_table', '?')}
Colonne valeur principale : {plan.get('col_valeur_principale', '-')}
Unité : {plan.get('unite_valeur', '')}

Génère une interprétation stratégique. Réponds UNIQUEMENT avec ce JSON valide :
{{
  "resume_executif": "2-3 phrases avec chiffres exacts tirés des KPI",
  "top3_insights": [
    {{"titre": "titre clair", "analyse": "détail avec chiffre", "impact": "fort|moyen|faible"}}
  ],
  "alertes": [
    {{"type": "risque|opportunite|anomalie", "description": "1 phrase", "urgence": "haute|moyenne|basse"}}
  ],
  "recommandations": [
    {{"priorite": 1, "action": "action concrète", "indicateur_cible": "KPI", "objectif_chiffre": "valeur"}}
  ],
  "score_commentaire": "justification du score {kpi.get('score_global', 50)}/100"
}}
"""

    texte, succes = appeler_gemini(cles, prompt, model=model)

    if not succes:
        return _interpreter_local(kpi, plan), "local"

    try:
        result = json.loads(_nettoyer_json(texte))
        result["score_global"] = kpi.get("score_global", 50)
        return result, "gemini"
    except Exception:
        return _interpreter_local(kpi, plan), "local"


def _interpreter_local(kpi: dict, plan: dict) -> dict:
    col_val  = plan.get("col_valeur_principale")
    domaine  = plan.get("domaine_label", "Données")
    nb       = kpi.get("nb_enregistrements", 0)
    total    = kpi.get(f"total_{col_val}", 0) if col_val else 0
    score    = kpi.get("score_global", 50)

    return {
        "resume_executif": (
            f"Dataset '{domaine}' - {nb:,} enregistrements analysés. "
            f"Score global : {score}/100. "
            f"{'Total ' + plan.get('unite_valeur','') + ' : ' + str(round(total, 2)) if total else 'Analyse locale disponible.'}"
        ),
        "top3_insights": [
            {"titre": "Volume des données", "analyse": f"{nb:,} enregistrements analysés", "impact": "moyen"},
            {"titre": "Score global", "analyse": f"Performance estimée : {score}/100", "impact": "moyen"},
        ],
        "alertes": [],
        "recommandations": [
            {"priorite": 1, "action": "Relancer avec Gemini disponible pour l'interprétation IA",
             "indicateur_cible": "Disponibilité Gemini", "objectif_chiffre": "100%"}
        ],
        "score_global": score,
        "score_commentaire": f"Score calculé localement par Pandas : {score}/100",
    }