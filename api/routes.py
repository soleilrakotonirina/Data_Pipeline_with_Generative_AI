# =============================================================================
# api/routes.py  -  v9  (Fix 422 top/{n} + Fix dates aberrantes + Fix groupement sidebar)
#
# CORRECTIONS v9 :
#
# 1. FIX 422 SUR /top/{n} :
#    - La route top_elements ne plante plus sur les tables de fait sans colonne valeur
#    - Recherche directe dans df pour trouver la meilleure colonne entité (libellés)
#    - Fallback robuste : si col_val absent → count par col_ent
#    - Si col_ent est un ID → cherche le libellé correspondant dans le df
#
# 2. FIX DATES ABERRANTES (2030, 1970) :
#    - _est_temporelle renforcé : exclut les colonnes dont les valeurs couvrent
#      une plage trop large pour être des années (ex: IDs 1..10000)
#    - Vérification supplémentaire : si n_unique > 200 → pas une date
#    - Les IDs auto-incrémentaux ne sont plus détectés comme "années"
#
# 3. DONNÉES GROUPEMENT (pour sidebar app.py) :
#    - _decouvrir_datasets() retourne maintenant "fichier_source" et "groupe_fichier"
#    - permet à app.py de regrouper par fichier source (ex: Donnees_Universitaires_4Tables)
#    - Route GET / expose ces informations de groupement
#
# =============================================================================

# =============================================================================
# PHILOSOPHIE :
#   S1_nettoyage.py v15 crée _JOINTE.csv → kpi_engine le découvre en priorité
#   → routes.py l'expose → dashboard/app.py l'affiche avec libellés corrects
# =============================================================================
# =============================================================================
#
# ROUTES :
#   GET /                              ← santé + liste datasets
#   GET /datasets                      ← tous les CSV disponibles
#   GET /donnees?dataset=nom           ← données brutes
#   GET /kpi?dataset=nom               ← KPI universels (Gemini-First)
#   GET /top/{n}?dataset=nom           ← top N
#   GET /categorie/{val}?dataset=nom   ← filtrage catégorie
#   GET /analyse?question=...          ← question langage naturel
#   GET /rapport?dataset=nom           ← rapport complet
#   GET /detecter?dataset=nom          ← plan détection Gemini
#   GET /graphique-config?dataset=nom  ← config graphique validée
# =============================================================================

import sys
import os
import json
import math
import asyncio
import re
from pathlib import Path
from typing import Optional

import pandas as pd
import numpy as np
from fastapi import APIRouter, HTTPException, Query

RACINE_PROJET = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE_PROJET))

from dotenv import load_dotenv
load_dotenv(RACINE_PROJET / ".env")

try:
    from google import genai
    SDK_DISPONIBLE = True
except ImportError:
    SDK_DISPONIBLE = False

from api.kpi_engine import (
    calculer_kpi_universel,
    detecter_domaine_et_plan,
    executer_plan_kpi,
    interpreter_kpi,
    charger_cles,
    _est_temporelle,
    _est_id,
    _est_valeur_reelle,
    _est_entite,
    _est_contact,
    appeler_gemini,
    _nettoyer_json,
)

# =============================================================================
# CONFIGURATION
# =============================================================================
DOSSIER_DATA = RACINE_PROJET / "data_structure"
CLES_API     = charger_cles()
MODEL_NAME   = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")


# =============================================================================
# FIX DATES ABERRANTES - _est_temporelle_strict
# =============================================================================

def _est_temporelle_strict(col: str, serie=None) -> bool:
    """
    Version renforcée de _est_temporelle.
    Évite les faux positifs sur les IDs auto-incrémentaux (1, 2, 3... 10000).
    
    Un ID comme 1..10000 ne peut PAS être une année (plage trop large).
    Une vraie colonne d'année a : min >= 1900, max <= 2100, n_unique <= 130.
    """
    col_l = col.lower().strip()
    
    # Mots-clés explicites → toujours temporelle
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
    if _RE_TEMPOREL_STRICT.search(col_l):
        return True
    
    # Vérification numérique STRICTE
    if serie is not None and pd.api.types.is_numeric_dtype(serie):
        v = serie.dropna()
        if len(v) == 0:
            return False
        
        mn, mx, nu = float(v.min()), float(v.max()), v.nunique()
        
        # FIX CRITIQUE : si n_unique > 200, c'est un ID, pas une date
        if nu > 200:
            return False
        
        # FIX CRITIQUE : si la plage dépasse 200 unités, pas une année/mois
        if (mx - mn) > 200:
            return False
        
        # Années valides : 1900-2100, max 130 valeurs uniques
        if 1900 <= mn and mx <= 2100 and nu <= 130:
            # Vérification supplémentaire : pas un ID séquentiel déguisé
            # Si toutes les valeurs sont consécutives sur une petite plage → ID
            if nu == (mx - mn + 1) and nu <= 10:
                return False  # ex: 1,2,3,4,5 → ID, pas des années
            return True
        
        # Mois valides : 1-12, max 12 valeurs uniques
        if 1 <= mn and mx <= 12 and nu <= 12:
            return True
    
    return False


# =============================================================================
# DÉCOUVERTE DES DATASETS - v9 (avec groupement par fichier source)
# =============================================================================

def _extraire_fichier_source(stem: str) -> str:
    """
    Extrait le nom du fichier source depuis le stem du dataset.
    
    Ex:
      Donnees_Universitaires_4Tables_Inscriptions → Donnees_Universitaires_4Tables
      Donnees_Universitaires_4Tables_JOINTE       → Donnees_Universitaires_4Tables
      exportations_madagascar                      → exportations_madagascar
    
    Stratégie : chercher les suffixes typiques des tables individuelles
    et les supprimer pour obtenir la base commune.
    """
    suffixes_tables = [
        "_JOINTE",
        "_Inscriptions", "_inscriptions",
        "_Etudiants", "_etudiants",
        "_Enseignants", "_enseignants",
        "_Cours", "_cours",
        "_Produits", "_produits",
        "_Clients", "_clients",
        "_Commandes", "_commandes",
        "_Employes", "_employes",
        "_Departements", "_departements",
        "_Categories", "_categories",
        "_Regions", "_regions",
        "_Districts", "_districts",
        "_Patients", "_patients",
        "_Medecins", "_medecins",
    ]
    
    for suffix in suffixes_tables:
        if stem.endswith(suffix):
            base = stem[:-len(suffix)]
            if base:
                return base
    
    # Heuristique : si le stem contient "_4Tables", "_3Tables" etc.
    # chercher la partie avant le dernier segment après le pattern
    match = re.match(r'^(.+_\d+[Tt]ables?)_(.+)$', stem)
    if match:
        return match.group(1)
    
    # Pas de suffixe reconnu → le dataset est seul dans son groupe
    return stem


def _score_dataset(stem: str, chemin: Path) -> int:
    """Score de priorité pour l'affichage."""
    score = 0
    sl = stem.lower()

    if sl.endswith("_jointe"):
        return 1000

    mots_fait = [
        "inscription", "transaction", "vente", "export", "import", "commande",
        "facture", "paiement", "mouvement", "consultation", "production",
    ]
    for m in mots_fait:
        if m in sl:
            score += 20

    mots_dim = ["cours", "enseignant", "produit", "type", "statut", "referentiel"]
    for m in mots_dim:
        if m in sl:
            score -= 5

    try:
        nb = sum(1 for _ in open(str(chemin))) - 1
        score += 15 if nb > 500 else (8 if nb > 100 else 3)
    except Exception:
        pass

    return score


def _decouvrir_datasets() -> dict:
    """
    Découverte récursive avec métadonnées de groupement.
    Retourne dict: stem → {chemin, fichier_source, groupe_fichier, type_table_local}
    """
    if not DOSSIER_DATA.exists():
        return {}

    csvs = {}
    for chemin in DOSSIER_DATA.rglob("*.csv"):
        stem = chemin.stem
        fichier_source = _extraire_fichier_source(stem)
        
        # Déterminer le type local
        if stem.upper().endswith("_JOINTE"):
            type_local = "jointe"
        elif chemin.parent.name.lower() == "mapping_tables":
            type_local = "jointe"
        elif chemin.parent.name.lower() == "core_data":
            # Heuristique : table de fait vs dimension
            mots_fait = ["inscription", "transaction", "vente", "commande", "mouvement"]
            if any(m in stem.lower() for m in mots_fait):
                type_local = "fait"
            else:
                type_local = "dimension"
        else:
            type_local = "standalone"
        
        csvs[stem] = {
            "chemin": chemin,
            "fichier_source": fichier_source,
            "type_local": type_local,
            "score": _score_dataset(stem, chemin),
        }

    # Trier par score décroissant
    csvs_tries = dict(sorted(csvs.items(), key=lambda x: -x[1]["score"]))
    return csvs_tries


def _datasets_groupes() -> dict:
    """
    Retourne les datasets organisés par groupe (fichier source).
    
    Structure :
    {
        "Donnees_Universitaires_4Tables": {
            "jointe": [...],
            "fait": [...],
            "dimension": [...],
            "standalone": [...]
        },
        "exportations_madagascar": {
            "standalone": [...]
        }
    }
    """
    all_ds = _decouvrir_datasets()
    groupes = {}
    
    for stem, meta in all_ds.items():
        src = meta["fichier_source"]
        t   = meta["type_local"]
        if src not in groupes:
            groupes[src] = {"jointe": [], "fait": [], "dimension": [], "standalone": []}
        groupes[src][t].append(stem)
    
    return groupes


def _nom_vers_chemin(dataset: str) -> Path:
    ds = _decouvrir_datasets()
    if dataset not in ds:
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{dataset}' introuvable. Disponibles : {list(ds.keys())[:10]}"
        )
    return ds[dataset]["chemin"]


# =============================================================================
# UTILITAIRES
# =============================================================================

def _sanitize(obj):
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj


def _charger_df(dataset: str) -> pd.DataFrame:
    chemin = _nom_vers_chemin(dataset)
    df = pd.read_csv(str(chemin))
    df.columns = (
        df.columns.str.strip().str.lower()
        .str.replace(r'\s+', '_', regex=True)
        .str.replace(r'[^\w]', '_', regex=True)
    )
    return df


def _label_naturel(col: str) -> str:
    if not col:
        return "?"
    col_clean = col
    for prefix in ["id_", "fk_", "cle_", "code_"]:
        if col_clean.lower().startswith(prefix):
            col_clean = col_clean[len(prefix):]
            break
    for suffix in ["_id", "_code", "_fk", "_pk"]:
        if col_clean.lower().endswith(suffix):
            col_clean = col_clean[:-len(suffix)]
            break
    return col_clean.replace("_", " ").replace("-", " ").title()


def _trouver_col_libelle_pour_id(df: pd.DataFrame, col_id: str) -> str | None:
    theme = col_id.lower()
    for prefix in ["id_", "fk_", "cle_", "code_", "num_"]:
        if theme.startswith(prefix):
            theme = theme[len(prefix):]
            break
    for suffix in ["_id", "_code", "_fk", "_num"]:
        if theme.endswith(suffix):
            theme = theme[:-len(suffix)]
            break

    mots_nom = ["nom", "name", "libelle", "label", "prenom", "titre", "designation"]
    cols_texte = [c for c in df.columns if df[c].dtype == "object"]

    for col in cols_texte:
        col_l = col.lower()
        if theme in col_l and any(m in col_l for m in mots_nom):
            return col

    for col in cols_texte:
        col_l = col.lower()
        if theme in col_l and not _est_id(col, None) and not _est_contact(col):
            if df[col].nunique() > 1:
                return col

    for col in cols_texte:
        if any(col.lower() == m or col.lower().startswith(m + "_") for m in mots_nom):
            if not _est_id(col, None):
                return col

    return None


def _meilleure_col_entite_depuis_df(df: pd.DataFrame, col_hint: str = None) -> str | None:
    """
    Retourne la meilleure colonne libellé depuis le df directement.
    Corrige les IDs en cherchant le libellé correspondant.
    JAMAIS retourne un ID pur.
    """
    # Si col_hint est fourni, vérifier si c'est un ID et chercher le libellé
    if col_hint and col_hint in df.columns:
        serie_hint = df[col_hint]
        if _est_id(col_hint, serie_hint if pd.api.types.is_numeric_dtype(serie_hint) else None):
            # C'est un ID → chercher le libellé correspondant
            alt = _trouver_col_libelle_pour_id(df, col_hint)
            if alt:
                return alt
        elif _est_entite(col_hint, serie_hint):
            return col_hint

    # Recherche directe : meilleure colonne entité dans le df
    priorites = ["nom", "name", "libelle", "prenom", "designation", "titre",
                 "categorie", "type", "region", "district", "filiere",
                 "matiere", "cours", "produit", "secteur", "specialite"]
    
    cols_texte = [
        c for c in df.select_dtypes(include=["object"]).columns
        if _est_entite(c, df[c]) and not _est_id(c, None) and not _est_contact(c)
    ]
    
    # Priorité 1 : colonnes avec mots-clés prioritaires
    for kw in priorites:
        for c in cols_texte:
            if kw in c.lower():
                return c
    
    # Priorité 2 : première colonne entité disponible
    if cols_texte:
        return cols_texte[0]
    
    return None


def _meilleure_col_entite(df: pd.DataFrame, col_hint: str = None) -> str | None:
    """Wrapper pour compatibilité."""
    return _meilleure_col_entite_depuis_df(df, col_hint)


def _label_count_metier(domaine_label: str) -> str:
    d = domaine_label.lower()
    mappings = {
        "inscription": "Nombre d'inscriptions",
        "etudiant": "Nombre d'étudiants",
        "enseignant": "Nombre d'enseignants",
        "cours": "Nombre de cours",
        "consultation": "Nombre de consultations",
        "vente": "Nombre de ventes",
        "transaction": "Nombre de transactions",
        "export": "Nombre d'exportations",
        "patient": "Nombre de patients",
        "eleve": "Nombre d'élèves",
    }
    for kw, label in mappings.items():
        if kw in d:
            return label
    nom_court = domaine_label.split("_")[0].split(" ")[0].lower()
    return f"Nombre de {nom_court}s"


# =============================================================================
# CONFIG GRAPHIQUE (avec labels naturels + fix dates)
# =============================================================================

def _config_graphique(df: pd.DataFrame, plan: dict) -> dict:
    col_val    = plan.get("col_valeur_principale")
    col_entite = plan.get("col_entite_principale")
    col_cat    = plan.get("col_categorie")
    col_date   = plan.get("col_date")
    type_table = plan.get("type_table", "standalone")
    domaine    = plan.get("domaine_label", "Données")

    cols_y = []
    cols_temporelles_exclues = []
    cols_contact_exclues = []

    for col in df.select_dtypes(include=[np.number]).columns:
        s = df[col]
        # FIX : utiliser _est_temporelle_strict
        if _est_temporelle_strict(col, s):
            cols_temporelles_exclues.append(col)
        elif _est_contact(col):
            cols_contact_exclues.append(col)
        elif _est_valeur_reelle(col, s):
            cols_y.append(col)

    cols_x = [
        col for col in df.select_dtypes(include=["object"]).columns
        if _est_entite(col, df[col]) and not _est_id(col, None)
    ]

    col_y = None
    if col_val and col_val in cols_y:
        col_y = col_val
    elif cols_y:
        kws = ["montant", "valeur", "total", "revenu", "note", "score", "credits", "prix"]
        for kw in kws:
            for c in cols_y:
                if kw in c.lower():
                    col_y = c
                    break
            if col_y:
                break
        if not col_y:
            col_y = cols_y[0]

    col_x = None
    col_entite_corrige = _meilleure_col_entite_depuis_df(df, col_entite)
    if col_entite_corrige and col_entite_corrige in cols_x:
        col_x = col_entite_corrige
    elif cols_x:
        col_x = cols_x[0]
    elif col_entite_corrige:
        # col_entite_corrige existe dans df mais pas dans cols_x (filtrage strict)
        # → l'inclure quand même
        col_x = col_entite_corrige

    col_couleur = None
    if col_cat and col_cat in df.columns and not _est_id(col_cat, None):
        if df[col_cat].nunique() <= 15 and col_cat != col_x:
            col_couleur = col_cat
    elif len(cols_x) > 1:
        for c in cols_x:
            if c != col_x and df[c].nunique() <= 15:
                col_couleur = c
                break

    mode_count = (type_table == "fait" and not col_y)

    avert = None
    if mode_count:
        lbl_count = _label_count_metier(domaine)
        avert = (
            f"Table de fait - graphiques basés sur {lbl_count.lower()}. "
            f"Pour des graphiques avec valeurs, utilisez la table JOINTE si disponible."
        )

    return {
        "col_y":                    col_y,
        "col_x":                    col_x,
        "col_couleur":              col_couleur,
        "cols_y_disponibles":       cols_y,
        "cols_x_disponibles":       cols_x,
        "cols_temporelles_exclues": cols_temporelles_exclues,
        "cols_contact_exclues":     cols_contact_exclues,
        "col_date_evolution":       col_date,
        "mode_count":               mode_count,
        "avertissement":            avert,
        "label_count_metier":       _label_count_metier(domaine),
        "labels_axes": {
            col_y: _label_naturel(col_y) if col_y else None,
            col_x: _label_naturel(col_x) if col_x else None,
        }
    }


# =============================================================================
# WRAPPERS SYNCHRONES POUR asyncio.to_thread
# =============================================================================

def _detecter_plan_sync(df: pd.DataFrame, mode: str) -> tuple:
    return detecter_domaine_et_plan(df, CLES_API, model=MODEL_NAME, mode=mode)


def _executer_kpi_sync(df: pd.DataFrame, plan: dict) -> dict:
    return executer_plan_kpi(df, plan)


def _interpreter_kpi_sync(kpi: dict, plan: dict, mode: str) -> tuple:
    return interpreter_kpi(kpi, plan, CLES_API, model=MODEL_NAME, mode=mode)


def _analyser_gemini_sync(prompt: str) -> tuple:
    return appeler_gemini(CLES_API, prompt, model=MODEL_NAME)


# =============================================================================
# ROUTEUR
# =============================================================================
router = APIRouter()


# ─── ROUTE 1 - Santé ──────────────────────────────────────────────────────────
@router.get("/", summary="Santé API + liste datasets groupés", tags=["Système"])
def racine():
    all_ds    = _decouvrir_datasets()
    groupes   = _datasets_groupes()

    ds_info = []
    for stem, meta in all_ds.items():
        chemin = meta["chemin"]
        try:
            df_t   = pd.read_csv(str(chemin), nrows=3)
            nb_lig = sum(1 for _ in open(str(chemin))) - 1

            ds_info.append({
                "dataset":        stem,
                "fichier":        chemin.name,
                "dossier":        chemin.parent.name,
                "fichier_source": meta["fichier_source"],
                "type_local":     meta["type_local"],
                "est_jointe":     meta["type_local"] == "jointe",
                "nb_lignes":      nb_lig,
                "nb_col":         len(df_t.columns),
                "score":          meta["score"],
                "url_kpi":        f"/kpi?dataset={stem}",
                "url_graphique":  f"/graphique-config?dataset={stem}",
            })
        except Exception:
            ds_info.append({"dataset": stem, "fichier": chemin.name})

    premier = list(all_ds.keys())[0] if all_ds else "mon_dataset"

    # Construire la liste groupée pour la sidebar
    groupes_sidebar = {}
    for src, types in groupes.items():
        groupes_sidebar[src] = {
            "jointe":     types.get("jointe", []),
            "fait":       types.get("fait", []),
            "dimension":  types.get("dimension", []),
            "standalone": types.get("standalone", []),
            "nb_tables":  sum(len(v) for v in types.values()),
        }

    return _sanitize({
        "statut":         "opérationnel",
        "version":        "9.0.0 - Fix 422 + Fix dates + Groupement sidebar",
        "sdk_gemini":     SDK_DISPONIBLE,
        "nb_cles":        len(CLES_API),
        "modele":         MODEL_NAME,
        "nb_datasets":    len(ds_info),
        "datasets":       ds_info,
        "groupes_fichier": groupes_sidebar,
        "routes": [
            "GET /", "GET /datasets",
            "GET /donnees?dataset=NOM",
            "GET /kpi?dataset=NOM",
            "GET /detecter?dataset=NOM",
            "GET /graphique-config?dataset=NOM",
            "GET /top/{n}?dataset=NOM",
            "GET /categorie/{valeur}?dataset=NOM",
            "GET /analyse?question=...&dataset=NOM",
            "GET /rapport?dataset=NOM",
        ],
        "exemples": [
            f"http://localhost:8006/kpi?dataset={premier}",
            f"http://localhost:8006/graphique-config?dataset={premier}",
            f"http://localhost:8006/analyse?question=Bilan+général&dataset={premier}",
        ],
    })


# ─── ROUTE 2 - Datasets ───────────────────────────────────────────────────────
@router.get("/datasets", summary="Liste tous les datasets avec groupement", tags=["Données"])
def lister_datasets():
    all_ds  = _decouvrir_datasets()
    groupes = _datasets_groupes()
    result  = []

    for stem, meta in all_ds.items():
        chemin = meta["chemin"]
        try:
            df_t   = pd.read_csv(str(chemin), nrows=0)
            nb_lig = sum(1 for _ in open(str(chemin))) - 1

            result.append({
                "dataset":         stem,
                "fichier":         chemin.name,
                "dossier":         chemin.parent.name,
                "chemin_relatif":  str(chemin.relative_to(RACINE_PROJET)),
                "fichier_source":  meta["fichier_source"],
                "type_local":      meta["type_local"],
                "est_table_jointe": meta["type_local"] == "jointe",
                "nb_lignes":       nb_lig,
                "nb_colonnes":     len(df_t.columns),
                "colonnes":        df_t.columns.tolist()[:10],
                "score":           meta["score"],
                "url_kpi":         f"/kpi?dataset={stem}",
                "url_graphique":   f"/graphique-config?dataset={stem}",
                "note": "Dataset principal (fait + dimensions)" if meta["type_local"] == "jointe" else None,
            })
        except Exception:
            result.append({"dataset": stem, "fichier": chemin.name})

    return _sanitize({
        "nb_total":       len(result),
        "datasets":       result,
        "groupes_fichier": _sanitize({
            src: {
                "jointe": types.get("jointe", []),
                "fait": types.get("fait", []),
                "dimension": types.get("dimension", []),
                "standalone": types.get("standalone", []),
            }
            for src, types in groupes.items()
        }),
    })


# ─── ROUTE 3 - Données brutes ─────────────────────────────────────────────────
@router.get("/donnees", summary="Données brutes", tags=["Données"])
def obtenir_donnees(
    dataset: str = Query(description="Nom du dataset"),
    limite:  int = Query(default=500, ge=1, le=5000),
):
    df     = _charger_df(dataset)
    chemin = _nom_vers_chemin(dataset)
    all_ds = _decouvrir_datasets()
    meta   = all_ds.get(dataset, {})

    df_lim = df.head(limite).where(pd.notnull(df.head(limite)), None)

    stats = {}
    for col in df.columns:
        flags = []
        # FIX : utiliser _est_temporelle_strict
        serie = df[col]
        if _est_temporelle_strict(col, serie if pd.api.types.is_numeric_dtype(serie) else None):
            flags.append("temporelle")
        if _est_id(col, serie if pd.api.types.is_numeric_dtype(serie) else None):
            flags.append("id")
        if _est_contact(col):
            flags.append("contact")
        if _est_valeur_reelle(col, serie):
            flags.append("valeur_kpi")
        if _est_entite(col, serie) and not _est_id(col, None):
            flags.append("entite_libelle")

        if pd.api.types.is_numeric_dtype(serie):
            v = serie.dropna()
            stats[col] = {
                "type":     "numérique",
                "label":    _label_naturel(col),
                "flags":    flags,
                "n_unique": int(serie.nunique()),
                "n_null":   int(serie.isna().sum()),
                "min":      round(float(v.min()), 2) if len(v) else None,
                "max":      round(float(v.max()), 2) if len(v) else None,
            }
        else:
            stats[col] = {
                "type":     "texte",
                "label":    _label_naturel(col),
                "flags":    flags,
                "n_unique": int(serie.nunique()),
                "n_null":   int(serie.isna().sum()),
                "exemples": serie.dropna().head(3).tolist(),
            }

    return _sanitize({
        "dataset":             dataset,
        "fichier":             chemin.name,
        "fichier_source":      meta.get("fichier_source", dataset),
        "type_local":          meta.get("type_local", "standalone"),
        "est_table_jointe":    meta.get("type_local") == "jointe",
        "nb_lignes":           len(df),
        "nb_colonnes":         len(df.columns),
        "colonnes":            df.columns.tolist(),
        "annotation_colonnes": stats,
        "limite":              limite,
        "nb_retourne":         len(df_lim),
        "donnees":             df_lim.to_dict("records"),
    })


# ─── ROUTE 4 - Détection ──────────────────────────────────────────────────────
@router.get("/detecter", summary="Détection Gemini du domaine et plan KPI", tags=["IA"])
async def detecter_domaine(
    dataset: str = Query(description="Nom du dataset"),
    mode:    str = Query(default="auto"),
):
    df = _charger_df(dataset)
    plan, source = await asyncio.to_thread(_detecter_plan_sync, df, mode)

    # FIX : utiliser _est_temporelle_strict
    excl_temp    = [c for c in df.columns if _est_temporelle_strict(c, df[c] if pd.api.types.is_numeric_dtype(df[c]) else None)]
    excl_id      = [c for c in df.columns if _est_id(c, df[c] if pd.api.types.is_numeric_dtype(df[c]) else None)]
    excl_contact = [c for c in df.columns if _est_contact(c)]

    col_ent_corrige = _meilleure_col_entite_depuis_df(df, plan.get("col_entite_principale"))

    return _sanitize({
        "dataset":           dataset,
        "est_table_jointe":  dataset.upper().endswith("_JOINTE"),
        "nb_lignes":         len(df),
        "source_detection":  source,
        "plan_kpi":          plan,
        "col_entite_corrigee": col_ent_corrige,
        "colonnes_exclues": {
            "temporelles": excl_temp,
            "ids":         excl_id,
            "contact":     excl_contact,
        },
        "urls": {
            "kpi":       f"/kpi?dataset={dataset}",
            "graphique": f"/graphique-config?dataset={dataset}",
            "analyse":   f"/analyse?question=Analyse+ces+données&dataset={dataset}",
        },
    })


# ─── ROUTE 5 - KPI ────────────────────────────────────────────────────────────
@router.get("/kpi", summary="KPI universels Gemini-First", tags=["Analyse"])
async def obtenir_kpi(
    dataset: str = Query(description="Nom du dataset"),
    mode:    str = Query(default="auto"),
):
    df = _charger_df(dataset)

    try:
        plan, src_det = await asyncio.to_thread(_detecter_plan_sync, df, mode)
        kpi           = await asyncio.to_thread(_executer_kpi_sync, df, plan)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur KPI : {e}")

    col_ent_corrige = _meilleure_col_entite_depuis_df(df, plan.get("col_entite_principale"))

    all_ds = _decouvrir_datasets()
    meta   = all_ds.get(dataset, {})

    return _sanitize({
        "dataset":          dataset,
        "fichier_source":   meta.get("fichier_source", dataset),
        "type_local":       meta.get("type_local", "standalone"),
        "est_table_jointe": meta.get("type_local") == "jointe",
        "nb_lignes":        len(df),
        "domaine_detecte":  plan.get("domaine", "?"),
        "domaine_label":    plan.get("domaine_label", "?"),
        "type_table":       plan.get("type_table", "?"),
        "source_detection": src_det,
        "plan_resume": {
            "col_valeur":     plan.get("col_valeur_principale"),
            "col_entite":     col_ent_corrige,
            "col_categorie":  plan.get("col_categorie"),
            "col_date":       plan.get("col_date"),
            "unite":          plan.get("unite_valeur", ""),
            "colonnes_fk":    plan.get("colonnes_fk", []),
            "note":           plan.get("note_methodologique", ""),
        },
        "kpi": kpi,
        "note_dataset": (
            "✅ Table jointe (fait + dimensions) - données complètes pour les graphiques"
            if meta.get("type_local") == "jointe"
            else f"Table {meta.get('type_local', 'individuelle')}"
        ),
    })


# ─── ROUTE 6 - Config graphique ───────────────────────────────────────────────
@router.get("/graphique-config", summary="Config graphique avec labels naturels", tags=["Analyse"])
async def graphique_config(
    dataset: str = Query(description="Nom du dataset"),
    mode:    str = Query(default="auto"),
):
    df   = _charger_df(dataset)
    plan, src = await asyncio.to_thread(_detecter_plan_sync, df, mode)
    cfg  = _config_graphique(df, plan)
    domaine = plan.get("domaine_label", "Données")

    all_ds = _decouvrir_datasets()
    meta   = all_ds.get(dataset, {})

    return _sanitize({
        "dataset":          dataset,
        "fichier_source":   meta.get("fichier_source", dataset),
        "type_local":       meta.get("type_local", "standalone"),
        "est_table_jointe": meta.get("type_local") == "jointe",
        "source_detection": src,
        "domaine_label":    domaine,
        "type_table":       plan.get("type_table", "?"),
        "unite":            plan.get("unite_valeur", ""),
        "graphique": {
            "col_y":          cfg["col_y"],
            "col_x":          cfg["col_x"],
            "col_couleur":    cfg["col_couleur"],
            "col_date":       plan.get("col_date"),
            "mode_count":     cfg["mode_count"],
        },
        "labels": {
            "col_y":          _label_naturel(cfg["col_y"]) if cfg["col_y"] else None,
            "col_x":          _label_naturel(cfg["col_x"]) if cfg["col_x"] else None,
            "label_count":    _label_count_metier(domaine),
            "titre_principal": f"{_label_naturel(cfg['col_y'])} par {_label_naturel(cfg['col_x'])}" if cfg["col_y"] and cfg["col_x"] else f"Distribution de {domaine}",
        },
        "selecteurs": {
            "cols_y_disponibles":       cfg["cols_y_disponibles"],
            "cols_x_disponibles":       cfg["cols_x_disponibles"],
            "cols_temporelles_exclues": cfg["cols_temporelles_exclues"],
            "cols_contact_exclues":     cfg["cols_contact_exclues"],
            "col_date_evolution":       cfg["col_date_evolution"],
        },
        "avertissement": cfg.get("avertissement"),
        "conseil": (
            "✅ Table jointe disponible - graphiques riches avec libellés naturels."
            if meta.get("type_local") == "jointe" else
            "💡 Lancez S1_nettoyage.py pour générer la table jointe si vous avez un Excel multi-tables."
        ),
    })


# ─── ROUTE 7 - Top N ──────────────────────────────────────────────────────────
@router.get("/top/{n}", summary="Top N éléments", tags=["Analyse"])
async def top_elements(
    n:       int = 5,
    dataset: str = Query(description="Nom du dataset"),
    mode:    str = Query(default="auto"),
):
    if not (1 <= n <= 50):
        raise HTTPException(status_code=400, detail=f"n entre 1 et 50 (reçu : {n})")

    df = _charger_df(dataset)
    plan, src = await asyncio.to_thread(_detecter_plan_sync, df, mode)

    col_val    = plan.get("col_valeur_principale")
    type_table = plan.get("type_table", "standalone")
    domaine    = plan.get("domaine_label", "Données")

    # FIX CRITIQUE : chercher la meilleure colonne entité directement dans df
    # La col_entite du plan peut être un ID → la corriger
    col_ent = _meilleure_col_entite_depuis_df(df, plan.get("col_entite_principale"))

    # Vérification que col_val est bien une colonne valeur réelle (pas un ID/date)
    if col_val and col_val in df.columns:
        serie_val = df[col_val]
        # FIX : si col_val est temporelle ou ID, la rejeter
        if _est_temporelle_strict(col_val, serie_val) or _est_id(col_val, serie_val):
            col_val = None
        # Chercher une vraie colonne valeur parmi les numériques
        if col_val is None:
            for c in df.select_dtypes(include=[np.number]).columns:
                if _est_valeur_reelle(c, df[c]):
                    col_val = c
                    break

    # ── Cas 1 : Table de fait ou pas de colonne valeur → top par COUNT ─────────
    if (not col_val or col_val not in df.columns or type_table == "fait") and col_ent:
        if col_ent not in df.columns:
            raise HTTPException(
                status_code=422,
                detail=f"Impossible de calculer un top : colonne '{col_ent}' absente du dataset '{dataset}'"
            )

        top_df = df[col_ent].value_counts().head(n).reset_index()
        top_df.columns = [col_ent, "count"]
        total_count = top_df["count"].sum()
        top_df["part_pct"] = np.clip(
            top_df["count"] / len(df) * 100, 0, 100
        ).round(1)
        top_df["rang"] = range(1, len(top_df) + 1)

        lbl_count = _label_count_metier(domaine)

        return _sanitize({
            "dataset":          dataset,
            "type_table":       type_table,
            "source_detection": src,
            "n_demande":        n,
            "col_entite":       col_ent,
            "col_entite_label": _label_naturel(col_ent),
            "col_valeur":       "count",
            "col_valeur_label": lbl_count,
            "note":             f"Classement par {lbl_count.lower()} (table de fait)",
            "top":              top_df.to_dict("records"),
        })

    # ── Cas 2 : Pas de colonne entité → chercher parmi toutes les colonnes texte
    if not col_ent:
        # Dernier recours : trouver n'importe quelle colonne texte avec peu de valeurs uniques
        for c in df.select_dtypes(include=["object"]).columns:
            if 2 <= df[c].nunique() <= 200 and not _est_contact(c):
                col_ent = c
                break

    if not col_ent and not col_val:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Impossible de calculer un top pour '{dataset}' : "
                f"aucune colonne entité (libellés) ni valeur trouvée. "
                f"Colonnes disponibles : {df.columns.tolist()}"
            )
        )

    # ── Cas 3 : Colonne valeur disponible → top par valeur ────────────────────
    if not col_val:
        # Chercher une colonne numérique valide
        for c in df.select_dtypes(include=[np.number]).columns:
            if _est_valeur_reelle(c, df[c]):
                col_val = c
                break

    if not col_val:
        raise HTTPException(
            status_code=422,
            detail=f"Aucune colonne de valeur numérique trouvée dans '{dataset}'"
        )

    total = float(df[col_val].sum())

    if col_ent and col_ent in df.columns:
        if df[col_ent].duplicated().any():
            top_df = df.groupby(col_ent)[col_val].sum().nlargest(n).reset_index()
        else:
            top_df = df.nlargest(n, col_val)[[col_ent, col_val]].reset_index(drop=True)
    else:
        top_df = df.nlargest(n, col_val)[[col_val]].reset_index(drop=True)

    top_df["part_pct"] = np.clip(
        (top_df[col_val] / total * 100) if total > 0 else 0, 0, 100
    ).round(1)
    top_df["rang"]     = range(1, len(top_df) + 1)
    top_df = top_df.where(pd.notnull(top_df), None)

    return _sanitize({
        "dataset":           dataset,
        "domaine_detecte":   plan.get("domaine_label", "?"),
        "source_detection":  src,
        "n_demande":         n,
        "col_entite":        col_ent,
        "col_entite_label":  _label_naturel(col_ent) if col_ent else None,
        "col_valeur":        col_val,
        "col_valeur_label":  _label_naturel(col_val),
        "unite":             plan.get("unite_valeur", ""),
        "total_general":     round(total, 2),
        "top":               top_df.to_dict("records"),
    })


# ─── ROUTE 8 - Filtrage catégorie ─────────────────────────────────────────────
@router.get("/categorie/{valeur_categorie}", summary="Filtrage par catégorie", tags=["Analyse"])
async def donnees_categorie(
    valeur_categorie: str,
    dataset:          str = Query(description="Nom du dataset"),
    mode:             str = Query(default="auto"),
):
    df   = _charger_df(dataset)
    plan, _ = await asyncio.to_thread(_detecter_plan_sync, df, mode)

    col_val    = plan.get("col_valeur_principale")
    cols_texte = [c for c in df.select_dtypes(include=["object"]).columns
                  if not _est_id(c, None) and not _est_contact(c)]
    col_trouvee = None
    df_filtre   = pd.DataFrame()

    for col in cols_texte:
        mask = df[col].astype(str).str.lower() == valeur_categorie.lower()
        if mask.sum() > 0:
            col_trouvee = col
            df_filtre   = df[mask]
            break

    if not col_trouvee or len(df_filtre) == 0:
        vals_dispo = {c: sorted(df[c].dropna().unique().tolist())[:15] for c in cols_texte[:3]}
        raise HTTPException(
            status_code=404,
            detail={"message": f"'{valeur_categorie}' introuvable", "disponibles": vals_dispo}
        )

    total_gen = float(df[col_val].sum())        if col_val and col_val in df.columns else 0
    total_cat = float(df_filtre[col_val].sum()) if col_val and col_val in df_filtre.columns else 0

    df_filtre = df_filtre.where(pd.notnull(df_filtre), None)

    return _sanitize({
        "dataset":               dataset,
        "domaine_detecte":       plan.get("domaine_label", "?"),
        "valeur_recherchee":     valeur_categorie,
        "colonne_filtree":       col_trouvee,
        "colonne_filtree_label": _label_naturel(col_trouvee),
        "nb_lignes":             len(df_filtre),
        "col_valeur":            col_val,
        "col_valeur_label":      _label_naturel(col_val) if col_val else None,
        "total_valeur":          round(total_cat, 2) if col_val else None,
        "unite":                 plan.get("unite_valeur", ""),
        "part_du_total_pct":     round(total_cat / total_gen * 100, 1) if total_gen else None,
        "donnees":               df_filtre.to_dict("records"),
    })


# ─── ROUTE 9 - Analyse Gemini ─────────────────────────────────────────────────
@router.get("/analyse", summary="Question en langage naturel", tags=["IA"])
async def analyse_gemini(
    question: str = Query(default="Donne les 3 insights les plus importants."),
    dataset:  str = Query(description="Nom du dataset"),
    mode:     str = Query(default="auto"),
):
    df = _charger_df(dataset)

    plan, src_det = await asyncio.to_thread(_detecter_plan_sync, df, mode)
    kpi           = await asyncio.to_thread(_executer_kpi_sync, df, plan)

    kpi_compact = _sanitize({
        k: v for k, v in kpi.items()
        if not isinstance(v, list) or len(str(v)) < 300
    })

    col_ent = _meilleure_col_entite_depuis_df(df, plan.get("col_entite_principale"))
    all_ds  = _decouvrir_datasets()
    meta    = all_ds.get(dataset, {})

    prompt = f"""
Tu es un expert analyste - domaine : {plan.get('domaine_label','?')}
Contexte : {plan.get('contexte_interpretation','Madagascar')}

Dataset : {dataset} - {len(df)} lignes
{"✅ TABLE JOINTE (fait + dimensions réunies)" if meta.get('type_local') == 'jointe' else "Table individuelle"}
Type table : {plan.get('type_table','?')}
Colonne valeur KPI : {plan.get('col_valeur_principale','-')} ({plan.get('unite_valeur','')})
Colonne libellés : {col_ent or '-'}
Axe temporel : {plan.get('col_date','-')}

KPI PANDAS (source de vérité) :
{json.dumps(kpi_compact, indent=2, ensure_ascii=False, default=str)[:2500]}

QUESTION : {question}

Réponds UNIQUEMENT avec un JSON valide. Pas de texte avant. Pas de ```.

{{
  "question": "{question}",
  "domaine": "{plan.get('domaine_label','?')}",
  "analyse": "réponse précise 2-3 phrases avec chiffres exacts tirés des KPI",
  "points_cles": ["point 1 avec chiffre", "point 2", "point 3"],
  "recommandations": ["recommandation concrète 1", "recommandation 2"],
  "score_confiance": 0
}}
"""

    texte, succes = await asyncio.to_thread(_analyser_gemini_sync, prompt)

    if not succes:
        return _sanitize({
            "question":         question,
            "dataset":          dataset,
            "domaine":          plan.get("domaine_label", "?"),
            "source":           "fallback_pandas",
            "source_detection": src_det,
            "analyse":          (
                f"Domaine : {plan.get('domaine_label','?')} - "
                f"Score global : {kpi.get('score_global',50)}/100 - "
                "Gemini indisponible. Consultez /kpi pour les chiffres détaillés."
            ),
            "points_cles":      [
                f"Score global : {kpi.get('score_global',50)}/100",
                f"{len(df)} lignes analysées",
                "Gemini indisponible - résultats Pandas disponibles via /kpi",
            ],
            "recommandations":  ["Relancez /analyse quand Gemini sera disponible"],
            "score_confiance":  0,
        })

    try:
        res = json.loads(_nettoyer_json(texte))
        res["dataset"]          = dataset
        res["source"]           = "gemini"
        res["source_detection"] = src_det
        return _sanitize(res)
    except json.JSONDecodeError:
        return _sanitize({
            "question":  question, "dataset": dataset,
            "source":    "gemini_texte_libre",
            "analyse":   texte,
            "points_cles": [], "recommandations": [],
            "score_confiance": 50,
        })


# ─── ROUTE 10 - Rapport complet ───────────────────────────────────────────────
@router.get("/rapport", summary="Rapport complet", tags=["IA"])
async def rapport_complet(
    dataset: str = Query(description="Nom du dataset"),
    mode:    str = Query(default="auto"),
):
    df = _charger_df(dataset)

    plan, src_det  = await asyncio.to_thread(_detecter_plan_sync, df, mode)
    kpi            = await asyncio.to_thread(_executer_kpi_sync, df, plan)
    interp, src_in = await asyncio.to_thread(_interpreter_kpi_sync, kpi, plan, mode)

    col_ent = _meilleure_col_entite_depuis_df(df, plan.get("col_entite_principale"))
    all_ds  = _decouvrir_datasets()
    meta    = all_ds.get(dataset, {})

    return _sanitize({
        "dataset":               dataset,
        "fichier_source":        meta.get("fichier_source", dataset),
        "type_local":            meta.get("type_local", "standalone"),
        "est_table_jointe":      meta.get("type_local") == "jointe",
        "nb_lignes":             len(df),
        "domaine_detecte":       plan.get("domaine", "?"),
        "domaine_label":         plan.get("domaine_label", "?"),
        "type_table":            plan.get("type_table", "?"),
        "source_detection":      src_det,
        "source_interpretation": src_in,
        "plan_kpi": {
            **plan,
            "col_entite_principale_corrigee": col_ent,
        },
        "kpi_pandas":    kpi,
        "interpretation": interp,
        "note": (
            "✅ Analyse complète sur la table jointe (données enrichies)"
            if meta.get("type_local") == "jointe"
            else "Analyse sur table individuelle"
        ),
    })

    # =============================================================================
# routes_reporting.py  -  v1
#
# ROUTES À AJOUTER À LA FIN DE api/routes.py
#
# COPIER CE CONTENU À LA FIN DE api/routes.py
# (après la dernière route existante, avant la fin du fichier)
#
# DÉPENDANCE : api/reporting_engine.py (à créer dans le même dossier)
#
# NOUVELLES ROUTES :
#   GET /reporting/status           ← état des rapports (tous les datasets)
#   GET /reporting/status/{dataset} ← état d'un dataset spécifique
#   GET /reporting/generate         ← génère les 4 MD pour un dataset
#   GET /reporting/generate-all     ← génère pour tous les datasets sans rapport
#   GET /reporting/read             ← lit le contenu d'un fichier MD
# =============================================================================

# À ajouter en haut de api/routes.py (dans les imports existants) :
#   from api.reporting_engine import (
#       rapport_existe, sauvegarder_rapports, lire_tous_rapports,
#       lister_tous_statuts, datasets_sans_rapport, statut_rapports,
#   )

# =============================================================================
# IMPORT (à ajouter dans api/routes.py - section imports)
# =============================================================================
from api.reporting_engine import (
    rapport_existe,
    sauvegarder_rapports,
    lire_tous_rapports,
    lister_tous_statuts,
    datasets_sans_rapport,
    statut_rapports,
    lire_configuration,
    lire_kpi_report,
    lire_visualisations_report,
    lire_classement_report,
)


# =============================================================================
# ROUTE R1 - Statut de tous les rapports
# =============================================================================
@router.get(
    "/reporting/status",
    summary="Statut des rapports Markdown pour tous les datasets",
    tags=["Reporting"],
)
def reporting_status_tous():
    """
    Retourne l'état des 4 fichiers Markdown pour chaque dataset.
    Permet au dashboard de savoir quels datasets sont en cache.
    """
    all_ds = _decouvrir_datasets()
    datasets_info = [
        {
            "dataset":        stem,
            "fichier_source": meta.get("fichier_source", stem),
            "type_local":     meta.get("type_local", "standalone"),
            "nb_lignes":      sum(1 for _ in open(str(meta["chemin"]))) - 1
                              if meta["chemin"].exists() else 0,
        }
        for stem, meta in all_ds.items()
    ]

    statuts = lister_tous_statuts(datasets_info)
    sans    = datasets_sans_rapport(datasets_info)

    return _sanitize({
        "nb_datasets":         len(statuts),
        "nb_avec_rapport":     sum(1 for s in statuts if s.get("complet")),
        "nb_sans_rapport":     len(sans),
        "datasets_a_generer":  [d["dataset"] for d in sans],
        "statuts":             statuts,
    })


# =============================================================================
# ROUTE R2 - Statut d'un dataset spécifique
# =============================================================================
@router.get(
    "/reporting/status/{dataset}",
    summary="Statut des rapports pour un dataset",
    tags=["Reporting"],
)
def reporting_status_dataset(dataset: str):
    all_ds = _decouvrir_datasets()
    if dataset not in all_ds:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset}' introuvable")
    meta = all_ds[dataset]
    s = statut_rapports(dataset, meta.get("fichier_source", dataset))
    return _sanitize(s)


# =============================================================================
# ROUTE R3 - Générer les rapports pour un dataset (Gemini appelé ici)
# =============================================================================
@router.get(
    "/reporting/generate",
    summary="Génère les 4 fichiers Markdown pour un dataset (Gemini 1 seule fois)",
    tags=["Reporting"],
)
async def reporting_generer(
    dataset:  str  = Query(description="Nom du dataset"),
    mode:     str  = Query(default="auto"),
    forcer:   bool = Query(default=False, description="Forcer la regénération même si déjà existant"),
):
    """
    Génère les 4 fichiers Markdown pour un dataset.
    Gemini est appelé UNE SEULE FOIS pour détecter le domaine et les KPI.
    Les rafraîchissements Streamlit lisent ensuite ces fichiers directement.

    - Si les rapports existent et forcer=False → retourne directement (aucun appel Gemini)
    - Si forcer=True → regénère systématiquement
    """
    all_ds = _decouvrir_datasets()
    if dataset not in all_ds:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset}' introuvable")

    meta           = all_ds[dataset]
    fichier_source = meta.get("fichier_source", dataset)

    # ── Vérifier si déjà généré ───────────────────────────────────────────────
    if not forcer and rapport_existe(dataset, fichier_source):
        rapports_lus = lire_tous_rapports(dataset, fichier_source)
        return _sanitize({
            "dataset":         dataset,
            "fichier_source":  fichier_source,
            "statut":          "deja_genere",
            "message":         "Rapports existants retournés (aucun appel Gemini)",
            "gemini_appele":   False,
            "rapports":        rapports_lus,
        })

    # ── Charger le DataFrame ──────────────────────────────────────────────────
    df = _charger_df(dataset)

    # ── Détection Gemini (1 seul appel) ───────────────────────────────────────
    plan, src_det = await asyncio.to_thread(_detecter_plan_sync, df, mode)

    # ── Config graphique ──────────────────────────────────────────────────────
    cfg_graph = _config_graphique(df, plan)

    # Enrichir avec les métadonnées du dataset
    cfg_complet = {
        **cfg_graph,
        "domaine":          plan.get("domaine", "?"),
        "domaine_label":    plan.get("domaine_label", "?"),
        "type_table":       plan.get("type_table", "standalone"),
        "type_local":       meta.get("type_local", "standalone"),
        "unite":            plan.get("unite_valeur", ""),
        "source_detection": src_det,
        "dataset":          dataset,
        "fichier_source":   fichier_source,
        "labels": {
            cfg_graph.get("col_y"):  _label_naturel(cfg_graph.get("col_y")) if cfg_graph.get("col_y") else None,
            cfg_graph.get("col_x"):  _label_naturel(cfg_graph.get("col_x")) if cfg_graph.get("col_x") else None,
        },
        "graphique": {
            "col_y":       cfg_graph.get("col_y"),
            "col_x":       cfg_graph.get("col_x"),
            "col_couleur": cfg_graph.get("col_couleur"),
            "col_date":    plan.get("col_date"),
            "mode_count":  cfg_graph.get("mode_count", False),
        },
        "selecteurs": {
            "cols_y_disponibles":        cfg_graph.get("cols_y_disponibles", []),
            "cols_x_disponibles":        cfg_graph.get("cols_x_disponibles", []),
            "cols_temporelles_exclues":  cfg_graph.get("cols_temporelles_exclues", []),
            "cols_contact_exclues":      cfg_graph.get("cols_contact_exclues", []),
            "col_date_evolution":        plan.get("col_date"),
        },
    }

    # ── Calcul KPI Pandas (pas Gemini) ────────────────────────────────────────
    kpi_vals = await asyncio.to_thread(_executer_kpi_sync, df, plan)

    col_ent_corrige = _meilleure_col_entite_depuis_df(df, plan.get("col_entite_principale"))

    kpi_data = _sanitize({
        "dataset":          dataset,
        "fichier_source":   fichier_source,
        "type_local":       meta.get("type_local", "standalone"),
        "est_table_jointe": meta.get("type_local") == "jointe",
        "nb_lignes":        len(df),
        "domaine_detecte":  plan.get("domaine", "?"),
        "domaine_label":    plan.get("domaine_label", "?"),
        "type_table":       plan.get("type_table", "?"),
        "source_detection": src_det,
        "plan_resume": {
            "col_valeur":    plan.get("col_valeur_principale"),
            "col_entite":    col_ent_corrige,
            "col_categorie": plan.get("col_categorie"),
            "col_date":      plan.get("col_date"),
            "unite":         plan.get("unite_valeur", ""),
        },
        "kpi": kpi_vals,
    })

    # ── Calcul Top 5 et Top 10 (Pandas uniquement) ────────────────────────────
    async def _top_local(n: int) -> dict:
        col_val = plan.get("col_valeur_principale")
        col_ent = _meilleure_col_entite_depuis_df(df, plan.get("col_entite_principale"))
        type_t  = plan.get("type_table", "standalone")

        if not col_val or type_t == "fait":
            if col_ent and col_ent in df.columns:
                top_df = df[col_ent].value_counts().head(n).reset_index()
                top_df.columns = [col_ent, "count"]
                total = top_df["count"].sum()
                top_df["part_pct"] = (top_df["count"] / len(df) * 100).clip(0, 100).round(1)
                top_df["rang"]     = range(1, len(top_df) + 1)
                return {
                    "n_demande":         n,
                    "col_entite":        col_ent,
                    "col_valeur":        "count",
                    "top":               top_df.to_dict("records"),
                    "unite":             "",
                    "note":              "Classement par nombre d'occurrences",
                }
            return {"n_demande": n, "top": [], "note": "Colonne entité introuvable"}

        if col_val not in df.columns:
            return {"n_demande": n, "top": [], "note": f"Colonne '{col_val}' absente"}

        total = float(df[col_val].sum())
        if col_ent and col_ent in df.columns:
            top_df = (
                df.groupby(col_ent)[col_val].sum()
                .nlargest(n).reset_index()
            )
        else:
            top_df = df.nlargest(n, col_val)[[col_val]].reset_index(drop=True)
            col_ent = col_val

        top_df["part_pct"] = (
            (top_df[col_val] / total * 100).clip(0, 100).round(1) if total > 0 else 0
        )
        top_df["rang"] = range(1, len(top_df) + 1)

        return {
            "n_demande":   n,
            "col_entite":  col_ent,
            "col_valeur":  col_val,
            "unite":       plan.get("unite_valeur", ""),
            "total_general": round(total, 2),
            "top":         top_df.to_dict("records"),
        }

    top5  = _sanitize(await _top_local(5))
    top10 = _sanitize(await _top_local(10))

    # ── Sauvegarder les 4 fichiers MD ─────────────────────────────────────────
    chemins = sauvegarder_rapports(
        dataset_stem=dataset,
        fichier_source=fichier_source,
        cfg=cfg_complet,
        kpi_data=kpi_data,
        top5=top5,
        top10=top10,
        df=df,
    )

    return _sanitize({
        "dataset":        dataset,
        "fichier_source": fichier_source,
        "statut":         "genere" if chemins.get("succes") else "erreur",
        "gemini_appele":  True,
        "source_gemini":  src_det,
        "message":        (
            "4 fichiers Markdown générés. Le dashboard les lira directement."
            if chemins.get("succes")
            else f"Erreur : {chemins.get('erreur')}"
        ),
        "chemins_crees":  chemins,
    })


# =============================================================================
# ROUTE R4 - Générer les rapports pour TOUS les datasets sans rapport
# =============================================================================
@router.get(
    "/reporting/generate-all",
    summary="Génère les rapports pour tous les datasets sans cache",
    tags=["Reporting"],
)
async def reporting_generer_tous(
    mode:   str  = Query(default="auto"),
    forcer: bool = Query(default=False),
):
    """
    Génère les rapports Markdown pour tous les datasets qui n'en ont pas encore.
    Si forcer=True, regénère tous les datasets.
    """
    all_ds = _decouvrir_datasets()
    resultats = []
    erreurs   = []

    for stem, meta in all_ds.items():
        fichier_source = meta.get("fichier_source", stem)
        if not forcer and rapport_existe(stem, fichier_source):
            resultats.append({"dataset": stem, "statut": "deja_genere", "gemini_appele": False})
            continue

        try:
            # Appel interne à la route generate
            df = _charger_df(stem)
            plan, src_det = await asyncio.to_thread(_detecter_plan_sync, df, mode)
            cfg_graph = _config_graphique(df, plan)

            cfg_complet = {
                **cfg_graph,
                "domaine":          plan.get("domaine", "?"),
                "domaine_label":    plan.get("domaine_label", "?"),
                "type_table":       plan.get("type_table", "standalone"),
                "type_local":       meta.get("type_local", "standalone"),
                "unite":            plan.get("unite_valeur", ""),
                "source_detection": src_det,
                "dataset":          stem,
                "fichier_source":   fichier_source,
                "labels": {
                    cfg_graph.get("col_y"): _label_naturel(cfg_graph.get("col_y")) if cfg_graph.get("col_y") else None,
                    cfg_graph.get("col_x"): _label_naturel(cfg_graph.get("col_x")) if cfg_graph.get("col_x") else None,
                },
                "graphique": {
                    "col_y":       cfg_graph.get("col_y"),
                    "col_x":       cfg_graph.get("col_x"),
                    "col_couleur": cfg_graph.get("col_couleur"),
                    "col_date":    plan.get("col_date"),
                    "mode_count":  cfg_graph.get("mode_count", False),
                },
                "selecteurs": {
                    "cols_y_disponibles":       cfg_graph.get("cols_y_disponibles", []),
                    "cols_x_disponibles":       cfg_graph.get("cols_x_disponibles", []),
                    "cols_temporelles_exclues": cfg_graph.get("cols_temporelles_exclues", []),
                    "cols_contact_exclues":     cfg_graph.get("cols_contact_exclues", []),
                    "col_date_evolution":       plan.get("col_date"),
                },
            }

            kpi_vals = await asyncio.to_thread(_executer_kpi_sync, df, plan)
            col_ent  = _meilleure_col_entite_depuis_df(df, plan.get("col_entite_principale"))
            kpi_data = _sanitize({
                "dataset": stem, "fichier_source": fichier_source,
                "domaine_label": plan.get("domaine_label", "?"),
                "type_local": meta.get("type_local", "standalone"),
                "nb_lignes": len(df), "source_detection": src_det,
                "plan_resume": {"col_valeur": plan.get("col_valeur_principale"),
                                "col_entite": col_ent,
                                "unite": plan.get("unite_valeur", "")},
                "kpi": kpi_vals,
            })

            # Top simplifié
            col_val = plan.get("col_valeur_principale")
            col_ent_r = col_ent
            top5_l = {"n_demande": 5, "top": [], "col_entite": col_ent_r, "col_valeur": col_val}
            top10_l = {"n_demande": 10, "top": [], "col_entite": col_ent_r, "col_valeur": col_val}

            if col_val and col_val in df.columns and col_ent_r and col_ent_r in df.columns:
                total = float(df[col_val].sum())
                for n_top, d_top in [(5, top5_l), (10, top10_l)]:
                    t = df.groupby(col_ent_r)[col_val].sum().nlargest(n_top).reset_index()
                    t["part_pct"] = (t[col_val] / total * 100).clip(0, 100).round(1) if total > 0 else 0
                    t["rang"]     = range(1, len(t) + 1)
                    d_top["top"]  = t.to_dict("records")
                    d_top["unite"] = plan.get("unite_valeur", "")
                    d_top["total_general"] = round(total, 2)
            elif col_ent_r and col_ent_r in df.columns:
                for n_top, d_top in [(5, top5_l), (10, top10_l)]:
                    vc = df[col_ent_r].value_counts().head(n_top).reset_index()
                    vc.columns = [col_ent_r, "count"]
                    vc["part_pct"] = (vc["count"] / len(df) * 100).clip(0, 100).round(1)
                    vc["rang"]     = range(1, len(vc) + 1)
                    d_top["top"]   = vc.to_dict("records")
                    d_top["col_valeur"] = "count"

            chemins = sauvegarder_rapports(
                dataset_stem=stem, fichier_source=fichier_source,
                cfg=cfg_complet, kpi_data=kpi_data,
                top5=_sanitize(top5_l), top10=_sanitize(top10_l),
                df=df,
            )

            resultats.append({
                "dataset":       stem,
                "statut":        "genere" if chemins.get("succes") else "erreur",
                "gemini_appele": True,
                "source_gemini": src_det,
                "erreur":        chemins.get("erreur"),
            })

        except Exception as e:
            erreurs.append({"dataset": stem, "erreur": str(e)})

    return _sanitize({
        "nb_total":    len(all_ds),
        "nb_generes":  sum(1 for r in resultats if r.get("statut") == "genere"),
        "nb_existants": sum(1 for r in resultats if r.get("statut") == "deja_genere"),
        "nb_erreurs":  len(erreurs),
        "resultats":   resultats,
        "erreurs":     erreurs,
    })


# =============================================================================
# ROUTE R5 - Lire le contenu d'un fichier MD
# =============================================================================
@router.get(
    "/reporting/read",
    summary="Lit le contenu JSON d'un fichier Markdown de rapport",
    tags=["Reporting"],
)
def reporting_lire(
    dataset:  str = Query(description="Nom du dataset"),
    fichier:  str = Query(
        description="Fichier à lire : configuration | kpi | visualisations | classement"
    ),
):
    """
    Retourne le contenu JSON extrait d'un fichier Markdown.
    Utilisé par le dashboard pour récupérer les données en cache.
    """
    all_ds = _decouvrir_datasets()
    if dataset not in all_ds:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset}' introuvable")

    meta           = all_ds[dataset]
    fichier_source = meta.get("fichier_source", dataset)

    lecteurs = {
        "configuration":  lire_configuration,
        "kpi":            lire_kpi_report,
        "visualisations": lire_visualisations_report,
        "classement":     lire_classement_report,
    }

    if fichier not in lecteurs:
        raise HTTPException(
            status_code=400,
            detail=f"Fichier '{fichier}' invalide. Valeurs : {list(lecteurs.keys())}"
        )

    donnees = lecteurs[fichier](dataset, fichier_source)

    if donnees is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Fichier '{fichier}' non trouvé pour '{dataset}'. "
                f"Générez les rapports via GET /reporting/generate?dataset={dataset}"
            )
        )

    return _sanitize({
        "dataset":        dataset,
        "fichier_source": fichier_source,
        "fichier":        fichier,
        "source":         "cache_markdown",
        "donnees":        donnees,
    })