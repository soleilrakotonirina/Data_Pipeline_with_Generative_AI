# =============================================================================
# dashboard/app.py  -  v18  (Reporting Cache - zéro Gemini au refresh)
#
# NOUVEAUTÉ v17 → v18 :
#
# SYSTÈME DE CACHE MARKDOWN (Reporting/) :
#   Gemini est appelé UNE SEULE FOIS par dataset (lors de la génération).
#   À chaque refresh Streamlit, les données sont lues depuis les fichiers
#   Markdown dans Reporting/ - aucun appel Gemini, chargement instantané.
#
#   Flux :
#     1. Streamlit démarre → vérifie /reporting/status/{dataset}
#     2. Si rapport présent → lit directement les MD (zéro Gemini)
#     3. Si rapport absent → affiche bouton "📥 Générer le rapport"
#        → Gemini appelé 1 seule fois → 4 fichiers MD créés
#        → dès ce moment, tous les refreshs lisent les MD
#
# NOUVELLE SECTION SIDEBAR :
#   📦 Reporting - cache
#     [badge vert] Cache actif depuis YYYY-MM-DD HH:MM
#     [bouton] 📥 Générer  (si absent)
#     [bouton] 🔄 Regénérer  (si présent)
#
# BADGE DANS L'EN-TÊTE :
#   📦 Cache · 2026-04-22  (si lecture depuis MD)
#   🔴 Live · Gemini actif  (si pas de cache)
#
# PRIORITÉ DE LECTURE (par ordre) :
#   1. Fichier Markdown Reporting/ (instantané, zéro Gemini)
#   2. API /graphique-config (Gemini appelé si pas de cache)
#   3. API /kpi (Gemini appelé si pas de cache)
#
# STYLE : inchangé depuis v17
# =============================================================================
import streamlit as st
import requests
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime
from pathlib import Path
import sys
import re

# ─── PAGE CONFIG EN PREMIER ───────────────────────────────────────────────────
st.set_page_config(
    page_title="DataSphere · Madagascar",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─── CSS ──────────────────────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from utils.css_loader import load_css
    load_css(Path(__file__).parent / "styles" / "theme.css")
except Exception:
    pass

# =============================================================================
# CONSTANTES
# =============================================================================
API_URL          = "http://localhost:8006"
TIMEOUT_FAST     = 10
TIMEOUT_KPI      = 120
TIMEOUT_IA       = 120
CACHE_TTL_COURT  = 180
CACHE_TTL_MOYEN  = 600

DOMAINE_ICONS = {
    "exportations":  "https://img.icons8.com/fluency/48/export.png",
    "economie":      "https://img.icons8.com/fluency/48/money-bag.png",
    "sante":         "https://img.icons8.com/fluency/48/heart-health.png",
    "education":     "https://img.icons8.com/fluency/48/graduation-cap.png",
    "universitaire": "https://img.icons8.com/fluency/48/graduation-cap.png",
    "inscriptions":  "https://img.icons8.com/fluency/48/edit-file.png",
    "etudiants":     "https://img.icons8.com/fluency/48/student-male.png",
    "enseignants":   "https://img.icons8.com/fluency/48/teacher.png",
    "cours":         "https://img.icons8.com/fluency/48/open-book.png",
    "gestion":       "https://img.icons8.com/fluency/48/combo-chart.png",
    "agriculture":   "https://img.icons8.com/fluency/48/wheat.png",
    "finance":       "https://img.icons8.com/fluency/48/bank.png",
    "default":       "https://img.icons8.com/fluency/48/database.png",
}

# =============================================================================
# DÉTECTION TEMPORELLE STRICTE v6 (inchangée)
# =============================================================================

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
    r"(^id[_\s]?$|[_\s]?id$|.*_id$|.*_code$|^code[_\s]?$"
    r"|^num[_\s]?$|^numero$|^matricule$|^uuid$|^pk$|^fk$|^cle_|^key_)",
    re.IGNORECASE,
)

_KEYWORDS_CONTACT = [
    "telephone", "tel", "phone", "mobile", "portable", "email", "mail",
    "adresse", "address", "rue", "ville", "commune", "cp", "postal",
    "fax", "url", "site", "web",
]

_KEYWORDS_VALEUR = [
    "montant", "valeur", "total", "chiffre", "ca", "revenu", "recette",
    "budget", "cout", "coût", "prix", "salaire", "score", "note", "taux",
    "pct", "percent", "ratio", "credits", "credit", "ects", "volume",
    "quantite", "qte", "effectif", "population", "consultations",
    "export", "import", "marge", "benefice", "ventes", "production",
    "rendement", "usd", "ariary", "eur", "million", "milliard", "heure",
    "count", "somme", "sum", "moyenne", "resultat", "note_finale",
    "mention_num", "note_moyenne",
]


def _dash_est_temporelle_strict(col: str, serie=None) -> bool:
    col_l = col.lower().strip()
    if _RE_TEMPOREL_STRICT.search(col_l):
        return True
    if serie is not None and pd.api.types.is_numeric_dtype(serie):
        v = serie.dropna()
        if len(v) == 0:
            return False
        mn  = float(v.min())
        mx  = float(v.max())
        nu  = int(v.nunique())
        if nu > 200:
            return False
        if (mx - mn) > 200:
            return False
        if nu <= 15:
            try:
                sv = sorted(v.unique())
                diffs = [sv[i+1] - sv[i] for i in range(len(sv) - 1)]
                if all(d == 1 for d in diffs):
                    return False
            except Exception:
                pass
        if 1900 <= mn and mx <= 2100 and nu <= 130:
            return True
        if 1 <= mn and mx <= 12 and 6 <= nu <= 12:
            return True
    return False


def _dash_est_contact(col: str) -> bool:
    return any(kw in col.lower() for kw in _KEYWORDS_CONTACT)


def _dash_est_id(col: str, serie=None) -> bool:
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


def _dash_est_valeur(col: str, serie: pd.Series) -> bool:
    if not pd.api.types.is_numeric_dtype(serie):
        return False
    if _dash_est_temporelle_strict(col, serie):
        return False
    if _dash_est_contact(col):
        return False
    if _dash_est_id(col, serie):
        return False
    v = serie.dropna()
    if len(v) < 2 or float(v.std()) == 0:
        return False
    return True


def _dash_est_entite(col: str, serie: pd.Series, max_u: int = 80) -> bool:
    if not (serie.dtype == "object" or str(serie.dtype).startswith("string")):
        return False
    if _RE_ID.match(col.lower().strip()):
        return False
    if _dash_est_contact(col):
        return False
    n_u, n_t = serie.nunique(), len(serie.dropna())
    if n_u < 2 or n_u > max_u:
        return False
    if n_t > 10 and (n_u / n_t) > 0.85:
        return False
    return True


def _label(col: str) -> str:
    if not col:
        return "?"
    col_clean = col
    for prefix in ["id_", "fk_", "cle_", "code_"]:
        if col_clean.lower().startswith(prefix):
            col_clean = col_clean[len(prefix):]
            break
    for suffix in ["_id", "_code", "_fk"]:
        if col_clean.lower().endswith(suffix):
            col_clean = col_clean[:-len(suffix)]
            break
    return col_clean.replace("_", " ").replace("-", " ").title()


def _trouver_col_nom_pour_id(df: pd.DataFrame, col_id: str) -> str | None:
    theme = col_id.lower()
    for prefix in ["id_", "fk_", "cle_", "code_", "num_"]:
        if theme.startswith(prefix):
            theme = theme[len(prefix):]
            break
    for suffix in ["_id", "_code", "_fk", "_num"]:
        if theme.endswith(suffix):
            theme = theme[:-len(suffix)]
            break

    cols_texte = [c for c in df.columns if df[c].dtype == "object"]
    mots_nom = ["nom", "name", "libelle", "label", "prenom", "titre", "designation"]

    for col in cols_texte:
        col_l = col.lower()
        if theme in col_l and any(m in col_l for m in mots_nom):
            return col
    for col in cols_texte:
        col_l = col.lower()
        if theme in col_l and not _dash_est_id(col, None) and not _dash_est_contact(col):
            if df[col].nunique() > 1:
                return col
    for col in cols_texte:
        col_l = col.lower()
        if any(col_l == m or col_l.startswith(m + "_") for m in mots_nom):
            if not _dash_est_id(col, None):
                return col
    return None


def _meilleure_col_label(df: pd.DataFrame, col_id_ou_val: str) -> str:
    if not col_id_ou_val or col_id_ou_val not in df.columns:
        return col_id_ou_val
    if _dash_est_entite(col_id_ou_val, df[col_id_ou_val]):
        return col_id_ou_val
    if _dash_est_id(col_id_ou_val, df[col_id_ou_val] if col_id_ou_val in df.columns else None):
        alt = _trouver_col_nom_pour_id(df, col_id_ou_val)
        if alt:
            return alt
    return col_id_ou_val


def _label_count_metier(domaine_label: str, col_entite: str = None) -> str:
    d = domaine_label.lower()
    e = (col_entite or "").lower()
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
        if kw in d or kw in e:
            return label
    nom_court = domaine_label.split("_")[0].split(" ")[0].title()
    return f"Nombre de {nom_court.lower()}"


# =============================================================================
# ÉVOLUTION TEMPORELLE (inchangée depuis v17)
# =============================================================================

def _preparer_evo_temporelle(df: pd.DataFrame, col_date: str, col_val: str | None) -> tuple:
    if col_date not in df.columns:
        return None, None, None, False, f"Colonne '{col_date}' absente du DataFrame"

    serie_date = df[col_date].copy()
    label_periode = _label(col_date)

    if pd.api.types.is_numeric_dtype(serie_date):
        try:
            p_min = float(serie_date.dropna().min())
            p_max = float(serie_date.dropna().max())
        except (ValueError, TypeError):
            return None, None, None, False, f"Impossible de lire la colonne '{col_date}'"

        if not (1900 <= p_min and p_max <= 2100):
            return None, None, None, False, (
                f"La colonne `{col_date}` ne contient pas de vraies années "
                f"(valeurs : {p_min:.0f}–{p_max:.0f}) - graphique d'évolution désactivé."
            )

        if col_val and col_val in df.columns:
            df_evo = df.groupby(col_date)[col_val].sum().reset_index()
            df_evo.columns = ["periode", "valeur"]
        else:
            df_evo = df.groupby(col_date).size().reset_index(name="count")
            df_evo.columns = ["periode", "count"]

        df_evo = df_evo.sort_values("periode")
        return df_evo, "periode", label_periode, True, None

    else:
        try:
            serie_dt = pd.to_datetime(serie_date, errors="coerce")
            nb_valides = serie_dt.notna().sum()

            if nb_valides == 0:
                return None, None, None, False, (
                    f"La colonne `{col_date}` ne contient pas de dates reconnues"
                )

            df_avec_annee = df.copy()
            df_avec_annee["_annee_evo"] = serie_dt.dt.year

            df_avec_annee = df_avec_annee[
                df_avec_annee["_annee_evo"].notna() &
                (df_avec_annee["_annee_evo"] >= 1900) &
                (df_avec_annee["_annee_evo"] <= 2100)
            ]

            if df_avec_annee.empty:
                return None, None, None, False, (
                    f"Aucune année valide trouvée dans `{col_date}`"
                )

            if col_val and col_val in df.columns:
                df_evo = df_avec_annee.groupby("_annee_evo")[col_val].sum().reset_index()
                df_evo.columns = ["periode", "valeur"]
            else:
                df_evo = df_avec_annee.groupby("_annee_evo").size().reset_index(name="count")
                df_evo.columns = ["periode", "count"]

            df_evo = df_evo.sort_values("periode")
            df_evo["periode"] = df_evo["periode"].astype(int)
            label_annee = f"Année (depuis {_label(col_date)})"
            return df_evo, "periode", label_annee, True, None

        except Exception as ex:
            return None, None, None, False, (
                f"Impossible de traiter la colonne `{col_date}` comme date : {ex}"
            )


# =============================================================================
# SIDEBAR GROUPEMENT (inchangée depuis v17)
# =============================================================================

def _extraire_suffixe_dataset(dataset_nom: str, fichier_source: str) -> str:
    if dataset_nom.upper().endswith("_JOINTE"):
        return "★ Table complète (JOINTE)"

    if fichier_source and fichier_source != dataset_nom and dataset_nom.startswith(fichier_source):
        suffixe = dataset_nom[len(fichier_source):]
        suffixe = suffixe.lstrip("_- ")
        if suffixe:
            return suffixe.replace("_", " ").title()

    label = dataset_nom.replace("_", " ").lower()
    if len(label) <= 28:
        return label
    return "…" + label[-25:]


def _construire_groupes_sidebar(datasets: list) -> dict:
    groupes = {}

    for ds in datasets:
        d_nom    = ds["dataset"]
        src      = ds.get("fichier_source", d_nom)
        type_loc = ds.get("type_local", "standalone")
        nb_lig   = ds.get("nb_lignes", "?")

        if src not in groupes:
            label_grp = src.replace("_", " ").title()
            if len(label_grp) > 38:
                label_grp = label_grp[:35] + "…"
            groupes[src] = {
                "label_groupe": label_grp,
                "jointe":     [],
                "fait":       [],
                "dimension":  [],
                "standalone": [],
            }

        suffixe = _extraire_suffixe_dataset(d_nom, src)
        entry = {
            "dataset":    d_nom,
            "label":      suffixe,
            "nb_lignes":  nb_lig,
            "type_local": type_loc,
        }

        groupes[src][type_loc].append(entry)

    return groupes


def _btn_dataset(d_nom: str, label: str, nb_lig, dataset_actif: str,
                 indent: int = 0, help_txt: str = "") -> bool:
    actif    = (d_nom == dataset_actif)
    prefix   = "\u00a0" * (indent * 3)
    indicator = "▶ " if actif else "   "
    btn_lbl  = f"{prefix}{indicator}{label}"

    return st.button(
        btn_lbl,
        key=f"ds_{d_nom}",
        use_container_width=True,
        type="primary" if actif else "secondary",
        help=help_txt or f"{d_nom} · {nb_lig} lignes",
    )


def _afficher_sidebar_datasets(groupes: dict, dataset_actif: str) -> str | None:
    nb_total_ds = sum(
        len(g["jointe"]) + len(g["fait"]) + len(g["dimension"]) + len(g["standalone"])
        for g in groupes.values()
    )
    st.markdown(f"**Datasets ({nb_total_ds})**")

    nouveau_dataset = None

    for src_nom, grp in groupes.items():
        nb_jointe    = len(grp["jointe"])
        nb_fait      = len(grp["fait"])
        nb_dimension = len(grp["dimension"])
        nb_standalone = len(grp["standalone"])
        nb_grp = nb_jointe + nb_fait + nb_dimension + nb_standalone
        est_multi = nb_grp > 1 or nb_jointe > 0 or nb_fait > 0 or nb_dimension > 0

        label_grp = grp["label_groupe"]

        st.markdown(
            f"""<div style="
                font-size:0.71rem;
                color:#f5c842;
                font-weight:700;
                margin:0.8rem 0 0.25rem 0;
                letter-spacing:0.05em;
                text-transform:uppercase;
                border-left:3px solid #f5c842;
                padding-left:0.5rem;
                line-height:1.3;
            ">📁 {label_grp}</div>""",
            unsafe_allow_html=True,
        )

        if grp["jointe"]:
            if est_multi:
                st.markdown(
                    '<div style="font-size:0.67rem;color:#7a8fc0;'
                    'margin:0.15rem 0 0.1rem 0.6rem;font-style:italic;">'
                    '★ Dataset principal</div>',
                    unsafe_allow_html=True,
                )
            for entry in grp["jointe"]:
                if _btn_dataset(
                    entry["dataset"], entry["label"], entry["nb_lignes"],
                    dataset_actif,
                    indent=1 if est_multi else 0,
                    help_txt=f"{entry['dataset']} · {entry['nb_lignes']} lignes · Table jointe complète",
                ):
                    nouveau_dataset = entry["dataset"]

        if grp["fait"]:
            if est_multi:
                st.markdown(
                    '<div style="font-size:0.67rem;color:#7a8fc0;'
                    'margin:0.3rem 0 0.1rem 0.6rem;font-style:italic;">'
                    '📊 Table de transactions</div>',
                    unsafe_allow_html=True,
                )
            for entry in grp["fait"]:
                if _btn_dataset(
                    entry["dataset"], entry["label"], entry["nb_lignes"],
                    dataset_actif,
                    indent=1 if est_multi else 0,
                    help_txt=f"{entry['dataset']} · {entry['nb_lignes']} lignes · Table de fait",
                ):
                    nouveau_dataset = entry["dataset"]

        if grp["dimension"]:
            if est_multi:
                st.markdown(
                    '<div style="font-size:0.67rem;color:#7a8fc0;'
                    'margin:0.3rem 0 0.1rem 0.6rem;font-style:italic;">'
                    '📋 Tables de référence</div>',
                    unsafe_allow_html=True,
                )
            for entry in grp["dimension"]:
                if _btn_dataset(
                    entry["dataset"], entry["label"], entry["nb_lignes"],
                    dataset_actif,
                    indent=1 if est_multi else 0,
                ):
                    nouveau_dataset = entry["dataset"]

        if grp["standalone"]:
            for entry in grp["standalone"]:
                if _btn_dataset(
                    entry["dataset"], entry["label"], entry["nb_lignes"],
                    dataset_actif,
                    indent=0,
                ):
                    nouveau_dataset = entry["dataset"]

        if est_multi:
            st.markdown("<div style='margin:0.2rem 0'></div>", unsafe_allow_html=True)

    return nouveau_dataset


def _cols_categoriques_depuis_df(df: pd.DataFrame) -> list:
    if df.empty:
        return []
    result = []
    for c in df.select_dtypes(include=["object"]).columns:
        if _dash_est_id(c, None):
            continue
        if _dash_est_contact(c):
            continue
        n_u = df[c].nunique()
        if n_u < 2 or n_u > 60:
            continue
        n_t = len(df[c].dropna())
        if n_t > 10 and (n_u / n_t) > 0.85:
            continue
        result.append(c)
    return result


# =============================================================================
# APPELS API
# =============================================================================

def _verifier_api() -> bool:
    try:
        r = requests.get(f"{API_URL}/", timeout=5)
        return r.status_code == 200
    except Exception:
        return False


@st.cache_data(ttl=CACHE_TTL_COURT)
def _api_get(endpoint: str, params: dict = None, timeout: int = TIMEOUT_KPI):
    try:
        r = requests.get(f"{API_URL}{endpoint}", params=params, timeout=timeout)
        r.raise_for_status()
        return r.json(), None
    except requests.exceptions.ConnectionError:
        return None, "connexion"
    except requests.exceptions.Timeout:
        return None, f"timeout ({timeout}s) - Gemini lent, réessayez"
    except Exception as e:
        return None, str(e)


def _api_get_nocache(endpoint: str, params: dict = None, timeout: int = TIMEOUT_IA):
    try:
        r = requests.get(f"{API_URL}{endpoint}", params=params, timeout=timeout)
        r.raise_for_status()
        return r.json(), None
    except requests.exceptions.ConnectionError:
        return None, "connexion"
    except requests.exceptions.Timeout:
        return None, f"timeout ({timeout}s)"
    except Exception as e:
        return None, str(e)


@st.cache_data(ttl=CACHE_TTL_MOYEN)
def _get_datasets():
    data, err = _api_get("/datasets", timeout=TIMEOUT_FAST)
    if err or not data:
        return []
    return data.get("datasets", [])


@st.cache_data(ttl=CACHE_TTL_COURT)
def _get_donnees(dataset: str, limite: int = 2000):
    data, err = _api_get("/donnees", {"dataset": dataset, "limite": limite}, timeout=TIMEOUT_FAST)
    if err or not data:
        return pd.DataFrame(), err
    return pd.DataFrame(data.get("donnees", [])), None


# =============================================================================
# NOUVELLES FONCTIONS DE CACHE MARKDOWN - v18
# =============================================================================

@st.cache_data(ttl=30)  # TTL court : on vérifie souvent si le rapport existe
def _get_reporting_status(dataset: str) -> dict | None:
    """Vérifie si les rapports MD existent pour ce dataset."""
    data, err = _api_get(
        f"/reporting/status/{dataset}",
        timeout=TIMEOUT_FAST
    )
    if err or not data:
        return None
    return data


@st.cache_data(ttl=CACHE_TTL_MOYEN)
def _get_cfg_depuis_cache(dataset: str) -> dict | None:
    """Lit la configuration graphique depuis le fichier MD (instantané, zéro Gemini)."""
    data, err = _api_get(
        "/reporting/read",
        {"dataset": dataset, "fichier": "configuration"},
        timeout=TIMEOUT_FAST,
    )
    if err or not data:
        return None
    return data.get("donnees")


@st.cache_data(ttl=CACHE_TTL_MOYEN)
def _get_kpi_depuis_cache(dataset: str) -> dict | None:
    """Lit les KPI depuis le fichier MD (instantané, zéro Gemini)."""
    data, err = _api_get(
        "/reporting/read",
        {"dataset": dataset, "fichier": "kpi"},
        timeout=TIMEOUT_FAST,
    )
    if err or not data:
        return None
    return data.get("donnees")


@st.cache_data(ttl=CACHE_TTL_MOYEN)
def _get_classement_depuis_cache(dataset: str) -> dict | None:
    """Lit le classement depuis le fichier MD (instantané, zéro Gemini)."""
    data, err = _api_get(
        "/reporting/read",
        {"dataset": dataset, "fichier": "classement"},
        timeout=TIMEOUT_FAST,
    )
    if err or not data:
        return None
    return data.get("donnees")


def _declencher_generation(dataset: str) -> dict | None:
    """Déclenche la génération des 4 fichiers MD (appelle Gemini 1 seule fois)."""
    data, err = _api_get_nocache(
        "/reporting/generate",
        {"dataset": dataset, "forcer": "false"},
        timeout=TIMEOUT_KPI,
    )
    if err or not data:
        return None
    return data


def _forcer_regeneration(dataset: str) -> dict | None:
    """Force la regénération des 4 fichiers MD."""
    data, err = _api_get_nocache(
        "/reporting/generate",
        {"dataset": dataset, "forcer": "true"},
        timeout=TIMEOUT_KPI,
    )
    if err or not data:
        return None
    return data


def _vider_cache_dataset(dataset: str):
    """Vide le cache Streamlit pour un dataset spécifique."""
    _get_reporting_status.clear()
    _get_cfg_depuis_cache.clear()
    _get_kpi_depuis_cache.clear()
    _get_classement_depuis_cache.clear()
    st.cache_data.clear()


# =============================================================================
# STYLE GRAPHIQUES (inchangé)
# =============================================================================

def _fig_style(fig, height: int = 340) -> go.Figure:
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="DM Sans, sans-serif", color="#7a8fc0"),
        margin=dict(l=0, r=0, t=36, b=0),
        height=height,
    )
    fig.update_xaxes(gridcolor="rgba(245,200,66,0.05)", linecolor="rgba(245,200,66,0.08)")
    fig.update_yaxes(gridcolor="rgba(245,200,66,0.05)", linecolor="rgba(245,200,66,0.08)")
    return fig


def _get_icon(domaine: str) -> str:
    d = (domaine or "").lower()
    for k in DOMAINE_ICONS:
        if k in d:
            return DOMAINE_ICONS[k]
    return DOMAINE_ICONS["default"]


# =============================================================================
# SESSION STATE
# =============================================================================
for key in ["chat", "dataset", "cfg_cache", "col_val_override", "col_ent_override"]:
    if key not in st.session_state:
        st.session_state[key] = [] if key == "chat" else None if key == "dataset" else {}


# =============================================================================
# VÉRIFICATION API
# =============================================================================
if not _verifier_api():
    st.markdown("""
    <div style="text-align:center;padding:4rem">
        <div style="font-size:3rem">⚡</div>
        <h2>API non disponible</h2>
        <p>Démarrez l'API dans un terminal :</p>
        <code style="background:#1a1a2e;padding:1rem;border-radius:8px;display:block;margin:1rem auto;max-width:500px">
            uvicorn api.main:app --reload --port 8006
        </code>
    </div>
    """, unsafe_allow_html=True)
    st.stop()


# =============================================================================
# DATASETS
# =============================================================================
datasets = _get_datasets()
if not datasets:
    st.error("Aucun dataset trouvé. Lancez `python data_cleaner/S1_nettoyage.py`.")
    st.stop()

if st.session_state.dataset is None:
    st.session_state.dataset = datasets[0]["dataset"]

dataset      = st.session_state.dataset
stems_dispos = [d["dataset"] for d in datasets]
if dataset not in stems_dispos:
    st.session_state.dataset = datasets[0]["dataset"]
    dataset = st.session_state.dataset

groupes_sidebar = _construire_groupes_sidebar(datasets)


# =============================================================================
# CHARGEMENT DONNÉES (toujours depuis l'API /donnees - rapide, pas de Gemini)
# =============================================================================
df, err_df = _get_donnees(dataset)
nb_total   = len(df)


# =============================================================================
# RÉSOLUTION DE LA CONFIG GRAPHIQUE - v18
# Priorité 1 : Reporting/ (MD cache, instantané)
# Priorité 2 : API /graphique-config (Gemini appelé)
# =============================================================================

# État du cache pour ce dataset
reporting_status = _get_reporting_status(dataset)
cache_actif      = reporting_status.get("complet", False) if reporting_status else False

# Horodatage du cache (depuis le fichier configuration.md)
cache_date_str = None
if cache_actif and reporting_status:
    cfg_stat = reporting_status.get("fichiers", {}).get("configuration", {})
    cache_date_str = cfg_stat.get("modifie_le")

# ── Tentative 1 : lire depuis le cache MD ────────────────────────────────────
cfg = None
cfg_source = "live"

if cache_actif:
    cfg_from_cache = _get_cfg_depuis_cache(dataset)
    if cfg_from_cache:
        cfg        = cfg_from_cache
        cfg_source = "cache"

# ── Tentative 2 : appel API Gemini (si pas de cache) ─────────────────────────
if cfg is None:
    if dataset not in st.session_state.cfg_cache:
        # Ne pas bloquer l'UI - afficher un message
        pass
    else:
        cfg = st.session_state.cfg_cache[dataset]
        cfg_source = "live_cache_streamlit"

# Extraire les variables de cfg
if cfg:
    domaine_label = cfg.get("domaine_label", "Données")
    unite         = cfg.get("unite", "")
    type_table    = cfg.get("type_table", cfg.get("type_local", "standalone"))
    g_cfg         = cfg.get("graphique", {})
    sel_cfg       = cfg.get("selecteurs", {})

    col_y_api     = g_cfg.get("col_y")
    col_x_api     = g_cfg.get("col_x")
    col_coul_api  = g_cfg.get("col_couleur")
    col_date_api  = g_cfg.get("col_date")
    mode_count    = g_cfg.get("mode_count", False)

    cols_y_dispo  = sel_cfg.get("cols_y_disponibles", [])
    cols_x_dispo  = sel_cfg.get("cols_x_disponibles", [])
    col_date_evo_brut = sel_cfg.get("col_date_evolution")
    avertissement  = cfg.get("avertissement")
    cols_temp_excl = sel_cfg.get("cols_temporelles_exclues", [])
    cols_cont_excl = sel_cfg.get("cols_contact_exclues", [])

    col_date_evo = None
    if col_date_evo_brut and not df.empty and col_date_evo_brut in df.columns:
        serie_d = df[col_date_evo_brut]
        if _dash_est_temporelle_strict(
            col_date_evo_brut,
            serie_d if pd.api.types.is_numeric_dtype(serie_d) else None
        ):
            col_date_evo = col_date_evo_brut
        elif serie_d.dtype == "object" and _RE_TEMPOREL_STRICT.search(col_date_evo_brut.lower()):
            col_date_evo = col_date_evo_brut

else:
    # Valeurs par défaut si aucune config disponible
    domaine_label = dataset.replace("_", " ").title()
    unite         = ""
    type_table    = "standalone"
    mode_count    = False
    col_y_api     = None
    col_x_api     = None
    col_coul_api  = None
    col_date_api  = None
    col_date_evo  = None
    cols_temp_excl = []
    cols_cont_excl = []
    avertissement  = None

    if not df.empty:
        cols_y_dispo = [c for c in df.select_dtypes(include=[np.number]).columns
                        if _dash_est_valeur(c, df[c])]
        cols_x_dispo = [c for c in df.select_dtypes(include=["object"]).columns
                        if _dash_est_entite(c, df[c])]
        col_y_api    = cols_y_dispo[0] if cols_y_dispo else None
        col_x_api    = cols_x_dispo[0] if cols_x_dispo else None
    else:
        cols_y_dispo = []
        cols_x_dispo = []

# Overrides de la sidebar
g_col_val = st.session_state.col_val_override.get(dataset, col_y_api)
g_col_ent = st.session_state.col_ent_override.get(dataset, col_x_api)

if not df.empty and g_col_ent:
    g_col_ent = _meilleure_col_label(df, g_col_ent)

if g_col_val and (not df.empty) and g_col_val not in df.columns:
    g_col_val = col_y_api
if g_col_ent and (not df.empty) and g_col_ent not in df.columns:
    g_col_ent = col_x_api

lbl_val  = _label(g_col_val) if g_col_val else "Valeur"
lbl_ent  = _label(g_col_ent) if g_col_ent else "Élément"
lbl_u    = f"({unite})" if unite else ""
icon_url = _get_icon(domaine_label)
lbl_count_metier = _label_count_metier(domaine_label, g_col_ent)

cols_zoom_df = _cols_categoriques_depuis_df(df)

if not df.empty:
    cols_x_dispo_labels = [
        c for c in cols_x_dispo
        if c in df.columns
        and not _dash_est_id(c, df[c] if pd.api.types.is_numeric_dtype(df[c]) else None)
    ]
    for c in cols_zoom_df:
        if c not in cols_x_dispo_labels:
            cols_x_dispo_labels.append(c)
else:
    cols_x_dispo_labels = []

df_filtre = df.copy()
if not df.empty and cols_x_dispo_labels:
    for col in cols_x_dispo_labels[:2]:
        if col in df.columns:
            vals = sorted(df[col].dropna().unique().tolist())
            if 2 <= len(vals) <= 20:
                sel = st.session_state.get(f"f_{col}_{dataset}", vals)
                df_filtre = df_filtre[df_filtre[col].isin(sel)] if sel else df_filtre

if not df.empty and g_col_val and g_col_val in df.columns and not mode_count:
    vmin = float(df[g_col_val].min())
    vmax = float(df[g_col_val].max())
    if vmax > vmin:
        seuil = st.session_state.get(f"seuil_{dataset}", vmin)
        df_filtre = df_filtre[df_filtre[g_col_val] >= seuil] if seuil > vmin else df_filtre


# =============================================================================
# SIDEBAR
# =============================================================================
with st.sidebar:
    st.markdown("""
    <div style="display:flex;align-items:center;gap:0.75rem;padding:1rem 0 0.5rem 0">
        <div style="font-size:2rem">🌿</div>
        <div>
            <div style="font-weight:700;font-size:1.1rem">DataSphere</div>
            <div style="font-size:0.7rem;color:gray">Madagascar · 2026</div>
        </div>
    </div>
    """, unsafe_allow_html=True)
    st.success("✓ API opérationnelle")
    st.markdown("<br>", unsafe_allow_html=True)

    # ── Sélection du dataset ──────────────────────────────────────────────────
    nouveau_dataset = _afficher_sidebar_datasets(groupes_sidebar, dataset)
    if nouveau_dataset and nouveau_dataset != dataset:
        st.session_state.dataset = nouveau_dataset
        st.session_state.chat    = []
        st.cache_data.clear()
        st.rerun()

    st.divider()

    # ── 📦 REPORTING - CACHE (NOUVEAU v18) ───────────────────────────────────
    st.markdown("**📦 Reporting - cache**")

    if cache_actif:
        date_affich = cache_date_str or "date inconnue"
        st.markdown(
            f'<div style="background:rgba(52,211,153,0.1);border:1px solid rgba(52,211,153,0.3);'
            f'border-radius:6px;padding:0.4rem 0.6rem;font-size:0.73rem;color:#34d399;margin:0.3rem 0">'
            f'✅ Cache actif<br>'
            f'<span style="color:#7a8fc0;font-size:0.68rem">{date_affich}</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
        if st.button("🔄 Regénérer le rapport", use_container_width=True, key=f"regen_{dataset}"):
            with st.spinner("Regénération en cours… (Gemini appelé 1 fois)"):
                result = _forcer_regeneration(dataset)
            if result:
                _vider_cache_dataset(dataset)
                st.success("✓ Rapport regénéré")
                st.rerun()
            else:
                st.error("Erreur lors de la regénération")
    else:
        st.markdown(
            '<div style="background:rgba(249,115,22,0.1);border:1px solid rgba(249,115,22,0.3);'
            'border-radius:6px;padding:0.4rem 0.6rem;font-size:0.73rem;color:#f97316;margin:0.3rem 0">'
            '🔴 Aucun cache<br>'
            '<span style="color:#7a8fc0;font-size:0.68rem">Gemini actif à chaque refresh</span>'
            '</div>',
            unsafe_allow_html=True,
        )
        if st.button("📥 Générer le rapport", use_container_width=True,
                     type="primary", key=f"gen_{dataset}"):
            with st.spinner("Génération en cours… (Gemini appelé 1 seule fois)"):
                result = _declencher_generation(dataset)
            if result and result.get("statut") in ("genere", "deja_genere"):
                _vider_cache_dataset(dataset)
                if cfg is None:
                    st.session_state.cfg_cache[dataset] = result.get("rapports", {}).get("configuration")
                st.success("✓ Rapport généré - refreshs instantanés désormais")
                st.rerun()
            else:
                st.error("Erreur lors de la génération")

    st.divider()

    # ── Configuration graphiques ──────────────────────────────────────────────
    if cols_y_dispo or cols_x_dispo_labels:
        st.markdown("**Configuration des graphiques**")

        if cols_y_dispo and not mode_count:
            idx_y = 0
            cur_y = st.session_state.col_val_override.get(dataset, col_y_api)
            if cur_y in cols_y_dispo:
                idx_y = cols_y_dispo.index(cur_y)
            choix_y = st.selectbox(
                "Colonne des valeurs",
                options=cols_y_dispo, index=idx_y,
                format_func=_label,
                key=f"sby_{dataset}",
                help="Valeur mesurable. Identifiants et colonnes temporelles exclus.",
            )
            st.session_state.col_val_override[dataset] = choix_y
            g_col_val = choix_y
            lbl_val   = _label(g_col_val)
        elif mode_count:
            st.info(f"📊 {lbl_count_metier} affiché par catégorie")

        if cols_x_dispo_labels:
            idx_x = 0
            cur_x = st.session_state.col_ent_override.get(dataset, g_col_ent)
            cur_x_label = _meilleure_col_label(df, cur_x) if cur_x and not df.empty else cur_x
            if cur_x_label in cols_x_dispo_labels:
                idx_x = cols_x_dispo_labels.index(cur_x_label)
            choix_x = st.selectbox(
                "Colonne des libellés (axe)",
                options=cols_x_dispo_labels, index=idx_x,
                format_func=_label,
                key=f"sbx_{dataset}",
                help="Ce qui apparaît sur l'axe du graphique",
            )
            st.session_state.col_ent_override[dataset] = choix_x
            g_col_ent = choix_x
            lbl_ent   = _label(g_col_ent)

        if cols_temp_excl or cols_cont_excl:
            with st.expander("ℹ️ Colonnes exclues des graphiques", expanded=False):
                if cols_temp_excl:
                    st.caption("**Temporelles :**")
                    for c in cols_temp_excl:
                        st.caption(f"• `{c}`")
                if cols_cont_excl:
                    st.caption("**Contacts :**")
                    for c in cols_cont_excl:
                        st.caption(f"• `{c}`")

        st.divider()

    # ── Filtres ───────────────────────────────────────────────────────────────
    st.markdown("**Filtres**")
    if not df.empty:
        for col in cols_x_dispo_labels[:2]:
            if col in df.columns:
                vals = sorted(df[col].dropna().unique().tolist())
                if 2 <= len(vals) <= 20:
                    sel = st.multiselect(
                        f"Filtrer par {_label(col)}",
                        options=vals, default=vals,
                        key=f"f_{col}_{dataset}",
                    )
                    if sel:
                        df_filtre = df_filtre[df_filtre[col].isin(sel)]

        if g_col_val and g_col_val in df.columns and not mode_count:
            vmin = float(df[g_col_val].min())
            vmax = float(df[g_col_val].max())
            if vmax > vmin:
                seuil = st.slider(
                    f"Valeur minimale de {lbl_val}",
                    vmin, vmax, vmin,
                    key=f"seuil_{dataset}",
                )
                df_filtre = df_filtre[df_filtre[g_col_val] >= seuil]

        st.caption(f"**{len(df_filtre)}** lignes affichées sur {nb_total} au total")

    st.divider()

    if cfg:
        src_badge = "🟢 Gemini" if cfg.get("source_detection") == "gemini" else "🟡 Local"
        badge_type = {
            "fait":       "🔗 Table de transactions",
            "dimension":  "📋 Table de référence",
            "standalone": "📊 Dataset",
            "jointe":     "★ Table complète",
        }.get(cfg.get("type_local", type_table), "📊")
        col_v_disp = lbl_val if not mode_count else lbl_count_metier
        st.caption(
            f"**{domaine_label}**  \n"
            f"{badge_type}  \n"
            f"Détection : {src_badge}  \n"
            f"Valeur : `{col_v_disp}`  \n"
            f"Libellés : `{g_col_ent or '-'}`  \n"
            f"Évolution : `{col_date_evo or 'aucune date détectée'}`"
        )

    st.divider()
    if st.button("↺ Vider le cache", use_container_width=True):
        st.cache_data.clear()
        st.session_state.cfg_cache          = {}
        st.session_state.col_val_override   = {}
        st.session_state.col_ent_override   = {}
        st.rerun()


# =============================================================================
# EN-TÊTE (avec badge cache - v18)
# =============================================================================

# Badge cache pour l'en-tête
if cache_actif and cache_date_str:
    date_courte = cache_date_str[:10] if cache_date_str else "?"
    badge_cache_html = (
        f'<span style="background:rgba(52,211,153,0.15);border:1px solid rgba(52,211,153,0.4);'
        f'border-radius:4px;padding:0.15rem 0.5rem;font-size:0.7rem;color:#34d399;'
        f'font-family:monospace">📦 Cache · {date_courte}</span>'
    )
elif cfg is not None:
    badge_cache_html = (
        '<span style="background:rgba(249,115,22,0.15);border:1px solid rgba(249,115,22,0.4);'
        'border-radius:4px;padding:0.15rem 0.5rem;font-size:0.7rem;color:#f97316;'
        'font-family:monospace">🔴 Live · Gemini actif</span>'
    )
else:
    badge_cache_html = (
        '<span style="background:rgba(249,115,22,0.15);border:1px solid rgba(249,115,22,0.4);'
        'border-radius:4px;padding:0.15rem 0.5rem;font-size:0.7rem;color:#f97316;'
        'font-family:monospace">⏳ Rapport non généré</span>'
    )

st.markdown(f"""
<div style="background:linear-gradient(135deg,#0a1628,#1a2e4a);
            border:1px solid rgba(245,200,66,0.2);border-radius:12px;
            padding:1.5rem 2rem;margin-bottom:1.5rem">
    <div style="font-size:0.65rem;color:#7a8fc0;font-family:monospace;
                letter-spacing:0.12em;text-transform:uppercase;margin-bottom:0.75rem">
        DATA → PANDAS → GEN AI → FASTAPI → STREAMLIT
    </div>
    <div style="display:flex;align-items:center;gap:1rem">
        <img src="{icon_url}" style="width:48px;height:48px;object-fit:contain;
                    filter:drop-shadow(0 0 12px rgba(245,200,66,0.4))"/>
        <div>
            <h1 style="margin:0;font-size:1.8rem">{domaine_label} - Madagascar</h1>
            <p style="margin:0.3rem 0 0 0;color:#7a8fc0;font-size:0.82rem">
                {datetime.now().strftime('%d/%m/%Y · %H:%M')} &nbsp;·&nbsp;
                {nb_total} enregistrements &nbsp;·&nbsp;
                <code style="font-size:0.7rem;color:#f5c842">{dataset}.csv</code>
                &nbsp;·&nbsp;
                {badge_cache_html}
            </p>
        </div>
    </div>
</div>
""", unsafe_allow_html=True)

# Message si pas de config disponible
if cfg is None:
    st.warning(
        "⚠️ Aucune configuration disponible pour ce dataset.  \n"
        "Cliquez **📥 Générer le rapport** dans la sidebar pour analyser les données avec Gemini "
        "(une seule fois - les refreshs suivants seront instantanés)."
    )

if avertissement:
    st.info(f"ℹ️ {avertissement}")


# =============================================================================
# MÉTRIQUES KPI - v18
# Priorité 1 : cache MD (instantané)
# Priorité 2 : API /kpi (Gemini)
# =============================================================================
st.markdown("### 📊 Indicateurs clés")

kpi_data = None
kpi_source = "live"

# Tentative 1 : cache MD
if cache_actif:
    kpi_from_cache = _get_kpi_depuis_cache(dataset)
    if kpi_from_cache:
        kpi_data   = kpi_from_cache
        kpi_source = "cache"

# Tentative 2 : API /kpi (si pas de cache)
err_kpi = None
if kpi_data is None:
    with st.spinner("Calcul des indicateurs…"):
        kpi_api, err_kpi = _api_get("/kpi", {"dataset": dataset}, timeout=TIMEOUT_KPI)
    if kpi_api and not err_kpi:
        kpi_data   = kpi_api
        kpi_source = "live"

if kpi_data and not err_kpi:
    kpi = kpi_data.get("kpi", {})
    metriques = []

    if mode_count or not g_col_val:
        metriques.append((lbl_count_metier, f"{kpi.get('nb_enregistrements', len(df)):,}"))
        metriques.append(("Score global", f"{kpi.get('score_global', 50)}/100"))

        for k in kpi:
            if k.startswith("distribution_") and isinstance(kpi[k], list):
                col_n = k.replace("distribution_", "")
                top3  = kpi[k][:3]
                if top3:
                    v0 = list(top3[0].values())
                    metriques.append((f"Principal {_label(col_n)}", f"{v0[0]} ({v0[-1]}%)"))
    else:
        for prefix in ["total_", "somme_"]:
            cle = f"{prefix}{g_col_val}"
            if kpi.get(cle) is not None:
                metriques.append((f"Total {lbl_val}", f"{kpi[cle]:,.0f} {unite}"))
                break

        if not metriques and g_col_val:
            for k, v in kpi.items():
                if k.startswith("total_") and isinstance(v, (int, float)) and v is not None:
                    metriques.append(("Total", f"{v:,.0f} {unite}"))
                    break

        metriques.append(("Nombre d'enregistrements", f"{kpi.get('nb_enregistrements', len(df)):,}"))
        metriques.append(("Score global", f"{kpi.get('score_global', 50)}/100"))

        if g_col_val and kpi.get(f"mediane_{g_col_val}"):
            metriques.append((f"Valeur médiane de {lbl_val}", f"{kpi[f'mediane_{g_col_val}']:,.0f} {unite}"))

        if kpi.get("coefficient_variation_pct") is not None:
            metriques.append(("Dispersion des valeurs", f"{kpi['coefficient_variation_pct']:.1f}%"))

    nb_m = min(len(metriques), 4)
    if nb_m > 0:
        cols_m = st.columns(nb_m)
        for i, (lbl_m, val_m) in enumerate(metriques[:nb_m]):
            cols_m[i].metric(lbl_m[:40], val_m)

    kpi_ratios = kpi.get("kpi_ratios", [])
    if kpi_ratios:
        st.markdown("<br>", unsafe_allow_html=True)
        cols_r = st.columns(min(len(kpi_ratios), 4))
        for i, r in enumerate(kpi_ratios[:4]):
            v_moy = r.get("moyenne", 0)
            lbl_r = r.get("label", r.get("nom", "?"))[:30]
            delta = None
            if r.get("objectif") and v_moy is not None:
                ecart = v_moy - float(r["objectif"])
                delta = f"Objectif: {r['objectif']} {r.get('unite','')} ({ecart:+.1f})"
            cols_r[i].metric(lbl_r, f"{v_moy:.2f} {r.get('unite','')}", delta=delta)

elif err_kpi:
    if "timeout" in str(err_kpi).lower():
        st.warning("⏳ Calcul en attente. Cliquez **↺ Vider le cache** et réessayez.")
    else:
        st.error(f"Indicateurs indisponibles : {err_kpi}")

st.divider()


# =============================================================================
# GRAPHIQUES (inchangés depuis v17)
# =============================================================================
st.markdown("### 📈 Visualisations")

has_val = bool(g_col_val and not df_filtre.empty and g_col_val in df_filtre.columns)
has_ent = bool(g_col_ent and not df_filtre.empty and g_col_ent in df_filtre.columns)

if df_filtre.empty:
    st.info("Aucune donnée avec les filtres actuels.")

elif mode_count or not has_val:
    st.markdown(f"""
    <div style="background:rgba(245,200,66,0.05);border:1px solid rgba(245,200,66,0.15);
                border-radius:8px;padding:0.75rem 1rem;margin-bottom:1rem">
        <b>📋 Tableau de données : {domaine_label}</b><br>
        <span style="color:#7a8fc0;font-size:0.85rem">
        Ce tableau montre les enregistrements et leur répartition.
        </span>
    </div>
    """, unsafe_allow_html=True)

    cols_cat_utiles = []
    for c in df_filtre.select_dtypes(include=["object"]).columns:
        if (
            _dash_est_entite(c, df_filtre[c])
            and not _dash_est_id(c, None)
            and not _dash_est_contact(c)
            and df_filtre[c].nunique() <= 30
            and df_filtre[c].nunique() >= 2
        ):
            cols_cat_utiles.append(c)

    if not cols_cat_utiles:
        st.info("Aucune colonne catégorielle disponible pour les graphiques.")
    else:
        nb_g = min(len(cols_cat_utiles), 4)
        grid_cols = st.columns(min(nb_g, 2))

        for i, col_c in enumerate(cols_cat_utiles[:nb_g]):
            with grid_cols[i % 2]:
                vc = df_filtre[col_c].value_counts().reset_index()
                vc.columns = [col_c, "nb"]
                vc = vc.sort_values("nb", ascending=True).tail(15)

                lbl_col = _label(col_c)
                lbl_axe_x = lbl_count_metier
                total_vc = vc["nb"].sum()
                vc["pct_txt"] = (vc["nb"] / total_vc * 100).round(1).astype(str) + "%"

                fig_c = px.bar(
                    vc, x="nb", y=col_c, orientation="h",
                    title=f"Répartition par {lbl_col}",
                    color="nb",
                    color_continuous_scale=[[0, "#1a2e4a"], [1, "#f5c842"]],
                    text="pct_txt",
                    labels={"nb": lbl_axe_x, col_c: lbl_col},
                )
                fig_c.update_traces(
                    marker_line_width=0,
                    textposition="outside",
                    textfont=dict(color="#f5c842", size=11),
                )
                fig_c = _fig_style(fig_c, height=max(280, len(vc) * 28 + 60))
                fig_c.update_layout(coloraxis_showscale=False, xaxis_title=lbl_axe_x, yaxis_title="")
                st.plotly_chart(fig_c, use_container_width=True, config={"displayModeBar": False})

                top1 = vc.sort_values("nb", ascending=False).iloc[0]
                pct1 = round(top1["nb"] / total_vc * 100, 1)
                st.caption(f"💡 **{top1[col_c]}** : {top1['nb']:,} enregistrements (**{pct1}%**)")

    if col_date_evo and col_date_evo in df_filtre.columns:
        df_evo, col_periode, label_periode, est_valide, msg_err = _preparer_evo_temporelle(
            df_filtre, col_date_evo, None
        )

        if est_valide and df_evo is not None and not df_evo.empty:
            st.markdown(f"**Évolution du {lbl_count_metier.lower()} par {label_periode} :**")
            col_y_evo = "count" if "count" in df_evo.columns else "valeur"
            fig_evo = px.bar(
                df_evo, x=col_periode, y=col_y_evo,
                color_discrete_sequence=["#f5c842"],
                text=col_y_evo,
                labels={col_periode: label_periode, col_y_evo: lbl_count_metier},
            )
            fig_evo.update_traces(texttemplate="%{text:,}", textposition="outside")
            fig_evo = _fig_style(fig_evo, height=280)
            st.plotly_chart(fig_evo, use_container_width=True, config={"displayModeBar": False})
        elif msg_err:
            st.info(f"ℹ️ {msg_err}")

else:
    col_g1, col_g2 = st.columns(2)

    with col_g1:
        if has_ent:
            titre_g1 = f"Classement : {lbl_val} {lbl_u} par {lbl_ent}"
        else:
            titre_g1 = f"Distribution de {lbl_val} {lbl_u}"
        st.markdown(f"**{titre_g1}**")

        if has_ent:
            if df_filtre[g_col_ent].duplicated().any():
                df_g1 = df_filtre.groupby(g_col_ent)[g_col_val].sum().reset_index()
            else:
                df_g1 = df_filtre[[g_col_ent, g_col_val]].copy()

            if len(df_g1) <= 50:
                df_g1 = df_g1.sort_values(g_col_val, ascending=True).tail(20)
                df_g1["texte"] = df_g1[g_col_val].apply(
                    lambda v: f"{v:,.0f} {unite}" if unite else f"{v:,.0f}"
                )
                fig1 = px.bar(
                    df_g1, x=g_col_val, y=g_col_ent, orientation="h",
                    color=g_col_val,
                    color_continuous_scale=[[0,"#1a2e4a"],[0.5,"#f5c842"],[1,"#f97316"]],
                    text="texte",
                    labels={g_col_val: f"{lbl_val} {lbl_u}", g_col_ent: ""},
                )
                fig1.update_traces(marker_line_width=0, textposition="outside",
                                   textfont=dict(color="#7a8fc0", size=10))
                fig1 = _fig_style(fig1)
                fig1.update_layout(coloraxis_showscale=False)
            else:
                fig1 = px.histogram(
                    df_filtre, x=g_col_val, nbins=30,
                    color_discrete_sequence=["#f5c842"],
                    labels={g_col_val: f"{lbl_val} {lbl_u}"},
                )
                fig1 = _fig_style(fig1)
        else:
            fig1 = px.histogram(
                df_filtre, x=g_col_val, nbins=20,
                color_discrete_sequence=["#f5c842"],
                labels={g_col_val: f"{lbl_val} {lbl_u}"},
            )
            fig1 = _fig_style(fig1)

        st.plotly_chart(fig1, use_container_width=True, config={"displayModeBar": False})

        if has_ent and has_val:
            top = df_filtre.loc[df_filtre[g_col_val].idxmax()]
            st.caption(f"🏆 **{top[g_col_ent]}** a la valeur la plus élevée ({top[g_col_val]:,.0f} {unite})")

    with col_g2:
        col_pie = None
        if col_coul_api and col_coul_api in df_filtre.columns and df_filtre[col_coul_api].nunique() <= 15:
            col_pie = col_coul_api
        elif has_ent and df_filtre[g_col_ent].nunique() <= 20:
            col_pie = g_col_ent

        titre_g2 = f"Part de chaque {_label(col_pie)}" if col_pie else f"Statistiques de {lbl_val}"
        st.markdown(f"**{titre_g2}**")

        if col_pie:
            df_g2 = df_filtre.groupby(col_pie)[g_col_val].sum().reset_index()
            total_g2 = df_g2[g_col_val].sum()
            fig2 = px.pie(
                df_g2, values=g_col_val, names=col_pie, hole=0.45,
                color_discrete_sequence=["#f5c842","#4da6ff","#34d399","#f97316","#a78bfa","#f87171"],
                labels={g_col_val: f"{lbl_val} {lbl_u}", col_pie: _label(col_pie)},
            )
            fig2.update_traces(
                textinfo="percent+label",
                textfont_size=12,
                marker=dict(line=dict(color="#05080f", width=2)),
            )
            fig2 = _fig_style(fig2)
            fig2.update_layout(showlegend=False)
            top_part = df_g2.sort_values(g_col_val, ascending=False).iloc[0]
            pct_top = round(top_part[g_col_val] / total_g2 * 100, 1)
            st.plotly_chart(fig2, use_container_width=True, config={"displayModeBar": False})
            st.caption(f"📊 **{top_part[col_pie]}** : **{pct_top}%** du total ({top_part[g_col_val]:,.0f} {unite})")
        else:
            fig2 = px.box(
                df_filtre, y=g_col_val,
                color_discrete_sequence=["#f5c842"],
                labels={g_col_val: f"{lbl_val} {lbl_u}"},
            )
            fig2 = _fig_style(fig2)
            st.plotly_chart(fig2, use_container_width=True, config={"displayModeBar": False})

    cols_y_autres = [
        c for c in df_filtre.select_dtypes(include=[np.number]).columns
        if c != g_col_val and _dash_est_valeur(c, df_filtre[c])
    ]

    if cols_y_autres:
        g_col_val2 = sorted(
            cols_y_autres,
            key=lambda c: sum(2 for kw in _KEYWORDS_VALEUR if kw in c.lower()),
            reverse=True
        )[0]
        lbl_val2 = _label(g_col_val2)

        st.markdown("<br>", unsafe_allow_html=True)
        st.markdown(
            f"**Relation entre {lbl_val} et {lbl_val2} - "
            f"chaque point représente {lbl_ent.lower() if has_ent else 'un enregistrement'}**"
        )

        fig3 = px.scatter(
            df_filtre.head(500), x=g_col_val, y=g_col_val2,
            color=col_coul_api if col_coul_api and col_coul_api in df_filtre.columns else None,
            hover_name=g_col_ent if has_ent else None,
            color_discrete_sequence=["#f5c842","#4da6ff","#34d399","#f97316","#a78bfa","#f87171"],
            labels={g_col_val: f"{lbl_val} {lbl_u}", g_col_val2: lbl_val2},
        )
        med_v2 = float(df_filtre[g_col_val2].median())
        fig3.add_hline(
            y=med_v2, line_dash="dash", line_color="rgba(245,200,66,0.4)",
            annotation_text=f"Médiane de {lbl_val2} : {med_v2:.1f}",
        )
        fig3 = _fig_style(fig3, height=380)
        st.plotly_chart(fig3, use_container_width=True, config={"displayModeBar": False})
        st.caption(f"💡 Survolez chaque point pour voir le détail. Médiane de {lbl_val2} : {med_v2:.1f}")

    if col_date_evo and col_date_evo in df_filtre.columns:
        df_evo, col_periode, label_periode, est_valide, msg_err = _preparer_evo_temporelle(
            df_filtre, col_date_evo, g_col_val
        )

        if est_valide and df_evo is not None and not df_evo.empty:
            st.markdown("<br>", unsafe_allow_html=True)
            st.markdown(f"**Évolution de {lbl_val} {lbl_u} selon {label_periode}**")
            col_y_evo = "valeur" if "valeur" in df_evo.columns else "count"

            fig4 = px.line(
                df_evo, x=col_periode, y=col_y_evo, markers=True,
                color_discrete_sequence=["#f5c842"],
                labels={col_periode: label_periode, col_y_evo: f"{lbl_val} {lbl_u}"},
            )
            fig4.update_traces(line_width=2.5)
            fig4 = _fig_style(fig4, height=300)
            st.plotly_chart(fig4, use_container_width=True, config={"displayModeBar": False})

            if len(df_evo) >= 2:
                v_debut = df_evo[col_y_evo].iloc[0]
                v_fin   = df_evo[col_y_evo].iloc[-1]
                evolution = ((v_fin - v_debut) / v_debut * 100) if v_debut != 0 else 0
                tendance = "📈 en hausse" if evolution > 0 else "📉 en baisse"
                st.caption(
                    f"{tendance} de **{abs(evolution):.1f}%** entre "
                    f"{df_evo[col_periode].iloc[0]} et {df_evo[col_periode].iloc[-1]}"
                )
        elif msg_err:
            st.info(f"ℹ️ {msg_err}")

st.divider()


# =============================================================================
# CLASSEMENT TOP N - v18
# Priorité 1 : cache MD (instantané)
# Priorité 2 : API /top/{n}
# =============================================================================
st.markdown("### 🏆 Classement")

col_tn, _ = st.columns([1, 4])
with col_tn:
    n_top = st.selectbox(
        "Afficher le top",
        [3, 5, 10], index=0,
        label_visibility="collapsed",
        key="topn_sel",
    )

# Tentative 1 : cache MD pour le classement
top_data = None
top_source = "live"

if cache_actif:
    classement_cache = _get_classement_depuis_cache(dataset)
    if classement_cache:
        # Le cache contient top5 et top10 - choisir selon n_top
        if n_top <= 5:
            top_raw = classement_cache.get("top5", {})
        else:
            top_raw = classement_cache.get("top10", {})

        # Tronquer à n_top si nécessaire
        top_list_full = top_raw.get("top", [])
        top_data = {
            **top_raw,
            "top": top_list_full[:n_top],
        }
        top_source = "cache"

# Tentative 2 : API /top/{n}
err_top = None
if top_data is None:
    with st.spinner(f"Chargement du classement…"):
        top_data, err_top = _api_get(f"/top/{n_top}", {"dataset": dataset}, timeout=TIMEOUT_KPI)

if err_top:
    if "timeout" in str(err_top).lower():
        st.warning("⏳ Classement en attente - réessayez dans quelques secondes.")
    elif "422" in str(err_top):
        st.warning(
            f"⚠️ Classement non disponible pour **{dataset}** - "
            f"table de fait sans colonne libellé détectable.  \n"
            f"Utilisez la **Table complète (JOINTE)** pour des classements enrichis."
        )
    else:
        st.error(f"Classement indisponible : {err_top}")
elif top_data:
    top_list    = top_data.get("top", [])
    col_val_top = top_data.get("col_valeur", "count")
    col_nom_top = top_data.get("col_entite", "")
    note_top    = top_data.get("note", "")

    if note_top:
        st.caption(f"ℹ️ {note_top}")

    if top_list:
        df_top = pd.DataFrame(top_list)

        if not col_nom_top or col_nom_top not in df_top.columns:
            txt_cols = [c for c in df_top.select_dtypes(include=["object"]).columns
                        if not _dash_est_contact(c) and not _dash_est_id(c, None)]
            col_nom_top = txt_cols[0] if txt_cols else None

        if col_nom_top and not df.empty:
            col_nom_top = _meilleure_col_label(df, col_nom_top)

        if not col_val_top or col_val_top not in df_top.columns:
            num_cols = [c for c in df_top.select_dtypes(include=["int64","float64"]).columns
                        if not _dash_est_temporelle_strict(c)]
            col_val_top = num_cols[0] if num_cols else None

        if col_val_top and col_nom_top and col_nom_top in df_top.columns:
            unite_top = top_data.get("unite", unite) or ""
            lbl_tv    = _label(col_val_top) if col_val_top != "count" else lbl_count_metier
            lbl_te    = _label(col_nom_top)

            st.markdown(f"**Top {n_top} · {lbl_tv}{f' ({unite_top})' if unite_top else ''} par {lbl_te}**")

            colors = ["#f5c842","#ffd966","#f0b830"] + ["#4da6ff"] * 20
            parts  = df_top.get("part_pct", [None]*len(df_top)).tolist() if "part_pct" in df_top else [None]*len(df_top)

            textes_barres = []
            for idx_r, row in df_top.iterrows():
                v = row.get(col_val_top, 0) or 0
                p = parts[list(df_top.index).index(idx_r)] if idx_r in df_top.index else None
                if p is not None:
                    textes_barres.append(f"{v:,.0f}  ({p:.1f}%)")
                else:
                    textes_barres.append(f"{v:,.0f}")

            fig_t = go.Figure(go.Bar(
                x=df_top[col_val_top],
                y=df_top[col_nom_top],
                orientation="h",
                marker=dict(color=colors[:len(df_top)], line=dict(width=0)),
                text=textes_barres,
                textposition="outside",
                textfont=dict(color="#7a8fc0", size=11),
            ))
            fig_t = _fig_style(fig_t, height=max(240, n_top * 52))
            fig_t.update_layout(
                yaxis=dict(autorange="reversed"),
                xaxis_title=f"{lbl_tv}{f' ({unite_top})' if unite_top else ''}",
            )
            st.plotly_chart(fig_t, use_container_width=True, config={"displayModeBar": False})

            if top_list:
                premier = df_top.iloc[0]
                v1 = premier.get(col_val_top, 0) or 0
                p1 = parts[0] if parts[0] is not None else None
                msg = f"🥇 **{premier[col_nom_top]}** : {v1:,.0f} {unite_top}"
                if p1:
                    msg += f" - **{p1:.1f}%** du total"
                st.caption(msg)

st.divider()


# =============================================================================
# TABLEAU DONNÉES (inchangé)
# =============================================================================
with st.expander("📋 Voir toutes les données (tableau complet)", expanded=False):
    if not df_filtre.empty:
        df_affich = df_filtre.reset_index(drop=True).copy()
        rename_map = {c: _label(c) for c in df_affich.columns}
        df_affich = df_affich.rename(columns=rename_map)

        st.dataframe(df_affich, use_container_width=True, height=320)
        c1, c2 = st.columns(2)
        c1.download_button(
            "↓ Télécharger en CSV",
            data=df_filtre.to_csv(index=False, encoding="utf-8"),
            file_name=f"{dataset}_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
            mime="text/csv",
            use_container_width=True,
        )
        c2.caption(f"{len(df_filtre)} lignes · {len(df_filtre.columns)} colonnes")
    else:
        st.info("Aucune donnée à afficher.")

st.divider()


# =============================================================================
# CHAT IA (inchangé depuis v17)
# =============================================================================
st.markdown("### 🤖 Posez vos questions à l'assistant IA")
st.markdown(
    f"Vous analysez : **{domaine_label}**.  \n"
    f"Tapez votre question en français.  ⏳ *La réponse peut prendre 20 à 60 secondes.*"
)

q_rapides = {
    "📊 Bilan général":       "Donne le bilan général de ces données avec les chiffres les plus importants.",
    "🔝 Meilleurs résultats": "Quels sont les 3 meilleurs résultats ? Cite les chiffres exacts.",
    "⚠️ Points à améliorer":  "Quels sont les points les plus préoccupants qui nécessitent une attention urgente ?",
    "💡 Recommandations":     "Donne 3 recommandations concrètes et chiffrées pour améliorer les résultats.",
}

qr = None
cols_q = st.columns(len(q_rapides))
for i, (lbl_q, prompt_q) in enumerate(q_rapides.items()):
    if cols_q[i].button(lbl_q, use_container_width=True, key=f"qr_{i}_{dataset}"):
        qr = prompt_q

ci, cb = st.columns([6, 1])
with ci:
    q_input = st.text_input(
        "question", label_visibility="collapsed",
        placeholder=f"Ex : Quel est le résultat le plus important pour {domaine_label} ?",
        key=f"chat_input_{dataset}",
    )
with cb:
    envoyer = st.button("Envoyer →", type="primary", use_container_width=True)

q_finale = qr or (q_input if envoyer and q_input else None)

if q_finale:
    with st.spinner("🤖 L'assistant analyse vos données… (20-60s)"):
        rep, err_r = _api_get_nocache("/analyse", {"question": q_finale, "dataset": dataset})

    if err_r:
        if "timeout" in str(err_r).lower():
            st.warning("⏳ L'assistant a mis trop de temps. Attendez 30 secondes et réessayez.")
        else:
            st.error(f"Erreur : {err_r}")
    elif rep:
        src = "gemini" if "gemini" in rep.get("source", "") else "local"
        st.session_state.chat.append({
            "q":      q_finale,
            "a":      rep.get("analyse", ""),
            "pts":    rep.get("points_cles", []),
            "recs":   rep.get("recommandations", []),
            "source": src,
            "heure":  datetime.now().strftime("%H:%M"),
        })

if st.session_state.chat:
    for msg in reversed(st.session_state.chat):
        src_lbl = "🟢 Réponse IA (Gemini)" if msg["source"] == "gemini" else "🟡 Réponse calculée (Pandas)"
        with st.chat_message("user"):
            st.write(f"**{msg['heure']}** - {msg['q']}")
        with st.chat_message("assistant"):
            st.caption(src_lbl)
            st.write(msg["a"])
            if msg["pts"]:
                st.markdown("**Points clés :**")
                for p in msg["pts"]:
                    st.write(f"• {p}")
            if msg["recs"]:
                st.markdown("**Recommandations :**")
                for r in msg["recs"]:
                    st.write(f"→ {r}")

    ce, ce2 = st.columns(2)
    if ce.button("🗑 Effacer la conversation", use_container_width=True):
        st.session_state.chat = []
        st.rerun()

    lignes = [
        f"# Rapport - {domaine_label}\n",
        f"Généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')}\n\n---\n\n",
    ]
    for i, m in enumerate(st.session_state.chat, 1):
        lignes += [
            f"## Question {i} · {m['heure']}\n\n",
            f"**Question :** {m['q']}\n\n",
            f"**Réponse ({m['source']}) :** {m['a']}\n\n",
        ]
        if m["pts"]:
            lignes += ["**Points clés :**\n"] + [f"- {p}\n" for p in m["pts"]] + ["\n"]
        if m["recs"]:
            lignes += ["**Recommandations :**\n"] + [f"- {r}\n" for r in m["recs"]] + ["\n"]
        lignes.append("---\n\n")

    ce2.download_button(
        "↓ Exporter le rapport",
        data="".join(lignes),
        file_name=f"rapport_{dataset}_{datetime.now().strftime('%Y%m%d_%H%M')}.md",
        mime="text/markdown",
        use_container_width=True,
    )

st.divider()


# =============================================================================
# ZOOM CATÉGORIE (inchangé depuis v17)
# =============================================================================
st.markdown("### 🔍 Analyser une catégorie spécifique")

if not df.empty and cols_zoom_df:
    c_z1, c_z2 = st.columns([1, 2])
    with c_z1:
        col_choisie = st.selectbox(
            "Choisir un critère",
            options=cols_zoom_df,
            format_func=_label,
            key=f"zoom_col_{dataset}",
        )
    with c_z2:
        if col_choisie:
            vals_z = sorted([str(v) for v in df[col_choisie].dropna().unique().tolist()])
            val_z  = st.selectbox(
                f"Valeur de « {_label(col_choisie)} »",
                options=vals_z,
                key=f"zoom_val_{dataset}",
            )

    if col_choisie and val_z:
        with st.spinner(f"Analyse de « {val_z} »…"):
            cat_d, err_c = _api_get(
                f"/categorie/{val_z}", {"dataset": dataset}, timeout=TIMEOUT_KPI
            )

        if cat_d and not err_c:
            c1, c2, c3 = st.columns(3)
            c1.metric(f"Enregistrements", cat_d.get("nb_lignes", 0))
            tv = cat_d.get("total_valeur", 0) or 0
            cv_col = cat_d.get("col_valeur", g_col_val or "")
            c2.metric(
                f"Total {_label(cv_col) if cv_col else lbl_val} {lbl_u}",
                f"{tv:,.1f}"
            )
            pp = cat_d.get("part_du_total_pct")
            c3.metric("Part dans le total général", f"{pp:.1f}%" if pp else "N/A")

            df_cat = pd.DataFrame(cat_d.get("donnees", []))
            if not df_cat.empty:
                df_cat_affich = df_cat.rename(columns={c: _label(c) for c in df_cat.columns})
                st.dataframe(df_cat_affich, use_container_width=True, height=260)
                st.download_button(
                    f"↓ Télécharger les données de « {val_z} »",
                    data=df_cat.to_csv(index=False, encoding="utf-8"),
                    file_name=f"{dataset}_{val_z}_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                )
        else:
            df_local_z = df[df[col_choisie].astype(str) == val_z]
            if not df_local_z.empty:
                c1, c2 = st.columns(2)
                c1.metric("Enregistrements", len(df_local_z))
                if has_val and g_col_val in df_local_z.columns:
                    c2.metric(f"Total {lbl_val}", f"{df_local_z[g_col_val].sum():,.1f} {unite}")
                df_local_affich = df_local_z.rename(columns={c: _label(c) for c in df_local_z.columns})
                st.dataframe(df_local_affich.reset_index(drop=True), use_container_width=True, height=260)
            else:
                st.warning(f"Aucune donnée pour « {val_z} ».")
else:
    if df.empty:
        st.info("Aucune donnée chargée.")
    else:
        st.info(
            "Aucune colonne catégorielle détectée dans ce dataset.  \n"
            f"Colonnes disponibles : `{'`, `'.join(df.select_dtypes(include=['object']).columns.tolist()[:5])}`"
        )


# =============================================================================
# FOOTER (inchangé)
# =============================================================================
st.markdown(f"""
<div style="margin-top:3rem;padding:1.5rem 0;border-top:1px solid rgba(255,255,255,0.1);
            text-align:center">
    <p style="font-family:monospace;font-size:0.65rem;color:gray;
              letter-spacing:0.1em;text-transform:uppercase">
        DataSphere · Madagascar 2026 &nbsp;·&nbsp;
        DATA → PANDAS → GEN AI → FASTAPI → STREAMLIT &nbsp;·&nbsp;
        {domaine_label} &nbsp;·&nbsp; {datetime.now().strftime('%d/%m/%Y %H:%M')}
    </p>
</div>
""", unsafe_allow_html=True)