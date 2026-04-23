# =============================================================================
# dashboard/assistant_complet.py  -  Section 4  (Assistant autonome)
# Pipeline : CSV → Pandas → Gemini → Streamlit (SANS FastAPI)
#
# USAGE :
#   streamlit run dashboard/assistant_complet.py
#
# FONCTIONNALITÉS :
#   • Chargement direct des CSV (pas besoin de l'API FastAPI)
#   • Nettoyage automatique des données
#   • Calcul des KPI avec Pandas + NumPy
#   • Visualisations Plotly interactives
#   • Chat Gemini avec historique multi-tours (3 derniers échanges)
#   • Filtres sidebar dynamiques
#   • Export CSV + rapport Markdown
# =============================================================================

import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
import os
import json
import time
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv

# SDK google-genai >= 1.0
try:
    from google import genai
    SDK_DISPONIBLE = True
except ImportError:
    SDK_DISPONIBLE = False

# =============================================================================
# CONFIGURATION DE LA PAGE - DOIT ÊTRE EN PREMIER
# =============================================================================
st.set_page_config(
    page_title="Assistant Analytique Madagascar",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# =============================================================================
# CHEMINS ET CONFIGURATION
# =============================================================================
RACINE_PROJET = Path(__file__).resolve().parent.parent
load_dotenv(RACINE_PROJET / ".env")

DOSSIER_DATA = RACINE_PROJET / "data_structure"

DATASETS_DISPONIBLES = {
    "Exportations Madagascar":   str(DOSSIER_DATA / "exportations_madagascar.csv"),
    "Santé - Districts":         str(DOSSIER_DATA / "sante_districts.csv"),
    "Éducation - Régions":       str(DOSSIER_DATA / "education_regions.csv"),
    "PME - Marketing":           str(DOSSIER_DATA / "pme_marketing.csv"),
}

# =============================================================================
# CSS
# =============================================================================
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Sora:wght@300;400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

    html, body, [class*="css"] {
        font-family: 'Sora', sans-serif;
    }

    .main-header {
        background: linear-gradient(135deg, #0D1117 0%, #161B22 60%, #1A2234 100%);
        padding: 1.8rem 2rem;
        border-radius: 14px;
        margin-bottom: 1.5rem;
        border: 1px solid #30363D;
        position: relative;
        overflow: hidden;
    }
    .main-header::before {
        content: '';
        position: absolute;
        top: -50%;
        right: -10%;
        width: 300px;
        height: 300px;
        background: radial-gradient(circle, rgba(46,160,67,0.15) 0%, transparent 70%);
        border-radius: 50%;
    }
    .main-header h1 {
        margin: 0;
        font-size: 1.7rem;
        font-weight: 700;
        color: #F0F6FC;
        letter-spacing: -0.02em;
    }
    .main-header p {
        margin: 0.4rem 0 0;
        color: #8B949E;
        font-size: 0.88rem;
        font-weight: 300;
    }
    .accent-green { color: #2EA043; }

    /* Badge source */
    .badge-gemini { background:#0D4B1C; color:#3FB950; padding:3px 10px; border-radius:20px; font-size:0.75rem; font-weight:500; font-family:'JetBrains Mono', monospace; }
    .badge-local  { background:#1C2E3D; color:#58A6FF; padding:3px 10px; border-radius:20px; font-size:0.75rem; font-weight:500; font-family:'JetBrains Mono', monospace; }

    /* KPI Cards */
    .kpi-row { display: flex; gap: 1rem; margin-bottom: 1rem; }
    .kpi-card {
        flex: 1;
        background: #161B22;
        border: 1px solid #30363D;
        border-radius: 10px;
        padding: 1rem 1.2rem;
        transition: border-color 0.2s;
    }
    .kpi-card:hover { border-color: #2EA043; }
    .kpi-label { color: #8B949E; font-size: 0.78rem; font-weight: 500; text-transform: uppercase; letter-spacing: 0.05em; }
    .kpi-value { color: #F0F6FC; font-size: 1.5rem; font-weight: 700; margin: 0.3rem 0; font-family:'JetBrains Mono', monospace; }
    .kpi-delta { color: #3FB950; font-size: 0.8rem; }

    /* Chat */
    .chat-wrapper { background: #0D1117; border: 1px solid #30363D; border-radius: 12px; padding: 1.2rem; }
    .msg-user {
        background: #1C2E3D;
        border: 1px solid #1F6FEB33;
        color: #A5C8F5;
        padding: 0.65rem 1rem;
        border-radius: 12px 12px 3px 12px;
        margin-bottom: 0.5rem;
        font-size: 0.87rem;
        max-width: 78%;
        margin-left: auto;
    }
    .msg-time { font-size: 0.72rem; color: #484F58; text-align: right; margin-bottom: 0.3rem; }
    .msg-bot {
        background: #161B22;
        border: 1px solid #30363D;
        color: #C9D1D9;
        padding: 0.8rem 1rem;
        border-radius: 3px 12px 12px 12px;
        margin-bottom: 1rem;
        font-size: 0.87rem;
        max-width: 85%;
        line-height: 1.6;
    }
    .msg-bot strong { color: #F0F6FC; }

    /* Buttons rapides */
    .stButton > button {
        background: #161B22;
        border: 1px solid #30363D;
        color: #C9D1D9;
        border-radius: 8px;
        font-size: 0.83rem;
        font-weight: 500;
        transition: all 0.2s;
    }
    .stButton > button:hover {
        background: #1C2E3D;
        border-color: #2EA043;
        color: #F0F6FC;
    }

    /* Sidebar */
    [data-testid="stSidebar"] {
        background: #0D1117;
        border-right: 1px solid #30363D;
    }
    [data-testid="stSidebar"] * { color: #C9D1D9 !important; }

    /* Masquer menu */
    #MainMenu { visibility: hidden; }
    footer    { visibility: hidden; }
    header    { visibility: hidden; }

    /* Selectbox, inputs */
    .stSelectbox > div > div { background: #161B22; border-color: #30363D; }
    .stTextInput > div > div > input { background: #161B22; border-color: #30363D; color: #C9D1D9; }

    /* Divider */
    hr { border-color: #21262D; }
</style>
""", unsafe_allow_html=True)


# =============================================================================
# CONFIGURATION GEMINI
# =============================================================================
def get_gemini_model():
    """Initialise le client Gemini avec rotation des clés."""
    if not SDK_DISPONIBLE:
        return None, None
    noms_cles = ["GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3",
                 "GEMINI_API_KEY_4", "GEMINI_API_KEY_5"]
    cles = [os.getenv(n, "").strip() for n in noms_cles if os.getenv(n, "").strip()]
    if not cles:
        return None, None
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    return cles, model_name


def appeler_gemini(cles, model_name, prompt):
    """Appel Gemini avec rotation des clés. Retourne (texte, succes)."""
    for cle in cles:
        client = genai.Client(api_key=cle)
        for _ in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name, contents=prompt
                )
                return response.text, True
            except Exception as e:
                msg = str(e)
                if "429" in msg or "quota" in msg.lower() or "exhausted" in msg.lower():
                    time.sleep(3)
                    continue
                break
    return None, False


# =============================================================================
# CHARGEMENT ET NETTOYAGE DES DONNÉES
# =============================================================================
@st.cache_data(ttl=300)
def charger_et_preparer(chemin_fichier: str) -> pd.DataFrame:
    """Charge et nettoie un fichier CSV. Cache 5 minutes."""
    if not Path(chemin_fichier).exists():
        return pd.DataFrame()

    try:
        df = pd.read_csv(chemin_fichier)
    except Exception:
        try:
            df = pd.read_csv(chemin_fichier, encoding="latin-1")
        except Exception:
            return pd.DataFrame()

    # Nettoyage automatique
    df = df.drop_duplicates()
    df = df.dropna(how="all")

    # Strip sur les colonnes texte
    for col in df.select_dtypes(include=["object"]).columns:
        df[col] = df[col].str.strip()

    return df


# =============================================================================
# CALCUL KPI AUTOMATIQUE (PANDAS + NUMPY)
# =============================================================================
def calculer_kpi_auto(df: pd.DataFrame) -> dict:
    """Calcule des KPI génériques sur n'importe quel DataFrame."""
    cols_num  = df.select_dtypes(include=["int64", "float64"]).columns.tolist()
    cols_text = df.select_dtypes(include=["object"]).columns.tolist()

    kpi = {
        "nb_lignes":    len(df),
        "nb_colonnes":  len(df.columns),
        "cols_texte":   cols_text,
        "cols_num":     cols_num,
    }

    for col in cols_num[:4]:  # max 4 colonnes numériques
        valeurs = df[col].dropna().values
        if len(valeurs) == 0:
            continue
        kpi[f"{col}_total"]   = round(float(np.sum(valeurs)), 2)
        kpi[f"{col}_moyenne"] = round(float(np.mean(valeurs)), 2)
        kpi[f"{col}_mediane"] = round(float(np.percentile(valeurs, 50)), 2)
        kpi[f"{col}_min"]     = round(float(np.min(valeurs)), 2)
        kpi[f"{col}_max"]     = round(float(np.max(valeurs)), 2)
        kpi[f"{col}_p75"]     = round(float(np.percentile(valeurs, 75)), 2)
        kpi[f"{col}_ecart_type"] = round(float(np.std(valeurs)), 2)

    if cols_text:
        for col in cols_text[:2]:
            kpi[f"{col}_nb_uniques"] = int(df[col].nunique())
            kpi[f"{col}_valeurs"]    = sorted(df[col].dropna().unique().tolist())[:10]

    return kpi


# =============================================================================
# INITIALISATION SESSION STATE
# =============================================================================
if "messages" not in st.session_state:
    st.session_state.messages = []

if "dataset_nom" not in st.session_state:
    st.session_state.dataset_nom = list(DATASETS_DISPONIBLES.keys())[0]


# =============================================================================
# SIDEBAR
# =============================================================================
with st.sidebar:
    st.markdown("### 🤖 Assistant Analytique")
    st.markdown("---")

    # Sélection dataset
    st.markdown("**📂 Dataset**")
    dataset_nom = st.selectbox(
        "Choisissez un dataset",
        options=list(DATASETS_DISPONIBLES.keys()),
        index=list(DATASETS_DISPONIBLES.keys()).index(st.session_state.dataset_nom),
        label_visibility="collapsed",
        key="select_dataset",
    )
    if dataset_nom != st.session_state.dataset_nom:
        st.session_state.dataset_nom = dataset_nom
        st.cache_data.clear()

    chemin = DATASETS_DISPONIBLES[dataset_nom]
    df = charger_et_preparer(chemin)

    if df.empty:
        st.error(f"Fichier introuvable :\n{Path(chemin).name}")
        st.info("Lancez d'abord : python data_cleaner/S1_nettoyage.py")
        st.stop()
    else:
        st.success(f"✓ {len(df)} lignes · {len(df.columns)} colonnes")

    st.markdown("---")
    st.markdown("**⚙️ Filtres**")

    df_filtre = df.copy()
    cols_texte = df.select_dtypes(include=["object"]).columns.tolist()

    for col in cols_texte[:2]:
        vals = df[col].dropna().unique().tolist()
        if 2 <= len(vals) <= 20:
            selection = st.multiselect(
                f"Filtrer : {col}",
                options=sorted(vals),
                default=sorted(vals),
                key=f"filtre_auto_{col}",
            )
            df_filtre = df_filtre[df_filtre[col].isin(selection)]

    st.caption(f"{len(df_filtre)}/{len(df)} lignes")
    st.markdown("---")

    # Statut Gemini
    cles, model_name = get_gemini_model()
    if cles:
        st.markdown(f'<span class="badge-gemini">🟢 Gemini actif ({len(cles)} clé(s))</span>', unsafe_allow_html=True)
    else:
        st.markdown('<span class="badge-local">🟡 Mode Pandas local</span>', unsafe_allow_html=True)

    st.markdown(f"Modèle : `{model_name or 'N/A'}`")
    st.markdown("---")

    if st.button("🔄 Vider le cache", use_container_width=True):
        st.cache_data.clear()
        st.rerun()


# =============================================================================
# EN-TÊTE PRINCIPAL
# =============================================================================
st.markdown(f"""
<div class="main-header">
    <h1>🤖 Assistant Analytique <span class="accent-green">Madagascar</span></h1>
    <p>{dataset_nom} &nbsp;·&nbsp; {len(df_filtre)} lignes affichées &nbsp;·&nbsp;
       Sans FastAPI - autonome &nbsp;·&nbsp; {datetime.now().strftime('%d/%m/%Y %H:%M')}</p>
</div>
""", unsafe_allow_html=True)


# =============================================================================
# SECTION 1 - MÉTRIQUES KPI AUTOMATIQUES
# =============================================================================
kpi = calculer_kpi_auto(df_filtre)
cols_num  = df_filtre.select_dtypes(include=["int64", "float64"]).columns.tolist()

st.subheader("📊 Métriques clés")

if cols_num:
    nb_metriques = min(4, len(cols_num))
    cols_met = st.columns(nb_metriques)

    for i, col in enumerate(cols_num[:nb_metriques]):
        with cols_met[i]:
            total_val = kpi.get(f"{col}_total", 0)
            moy_val   = kpi.get(f"{col}_moyenne", 0)

            # Choisir total ou moyenne selon l'amplitude
            if total_val > 10_000:
                label_val = f"{total_val:,.1f}"
                sous_label = f"Σ total"
            else:
                label_val = f"{moy_val:,.2f}"
                sous_label = "Moyenne"

            st.metric(
                label=col.replace("_", " ").title()[:28],
                value=label_val,
                help=f"Min: {kpi.get(f'{col}_min', 0):.2f} | Max: {kpi.get(f'{col}_max', 0):.2f} | Médiane: {kpi.get(f'{col}_mediane', 0):.2f}"
            )
else:
    st.info("Aucune colonne numérique détectée.")

st.divider()


# =============================================================================
# SECTION 2 - VISUALISATIONS
# =============================================================================
st.subheader("📈 Visualisations")

cols_texte_vis = df_filtre.select_dtypes(include=["object"]).columns.tolist()
cols_num_vis   = df_filtre.select_dtypes(include=["int64", "float64"]).columns.tolist()

col_g1, col_g2 = st.columns(2)

with col_g1:
    st.markdown("**Distribution**")
    if cols_texte_vis and cols_num_vis:
        col_x = cols_texte_vis[0]
        col_y = cols_num_vis[0]

        df_g = df_filtre.groupby(col_x)[col_y].sum().reset_index()
        df_g = df_g.sort_values(col_y, ascending=True)

        fig1 = px.bar(
            df_g,
            x=col_y,
            y=col_x,
            orientation="h",
            title=f"{col_y.replace('_',' ').title()} par {col_x.replace('_',' ').title()}",
            color=col_y,
            color_continuous_scale="Greens",
        )
        fig1.update_layout(
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            showlegend=False,
            coloraxis_showscale=False,
            height=380,
            margin=dict(l=0, r=10, t=40, b=0),
            xaxis=dict(gridcolor="#21262D"),
            yaxis=dict(gridcolor="#21262D"),
        )
        st.plotly_chart(fig1, use_container_width=True)
    else:
        st.info("Données insuffisantes.")

with col_g2:
    st.markdown("**Statistiques et percentiles**")
    if cols_num_vis:
        col_stat = cols_num_vis[0]
        valeurs  = df_filtre[col_stat].dropna().values

        if len(valeurs) > 0:
            p25 = float(np.percentile(valeurs, 25))
            p50 = float(np.percentile(valeurs, 50))
            p75 = float(np.percentile(valeurs, 75))

            if cols_texte_vis:
                df_plot = df_filtre[[cols_texte_vis[0], col_stat]].copy()
                df_plot["segment"] = np.select(
                    [df_plot[col_stat] >= p75, df_plot[col_stat] >= p50],
                    ["🟢 Top 25%", "🟡 Médian"],
                    default="🔴 Bas 25%"
                )
                couleurs_seg = {
                    "🟢 Top 25%": "#2EA043",
                    "🟡 Médian":  "#E3B341",
                    "🔴 Bas 25%": "#CF222E",
                }
                df_plot["couleur"] = df_plot["segment"].map(couleurs_seg)
                df_sorted = df_plot.sort_values(col_stat, ascending=True)

                fig2 = go.Figure(go.Bar(
                    y=df_sorted[cols_texte_vis[0]],
                    x=df_sorted[col_stat],
                    orientation="h",
                    marker_color=df_sorted["couleur"],
                    name=col_stat,
                ))
                fig2.add_vline(x=p25, line_dash="dot",  line_color="#CF222E",
                               annotation_text=f"P25 ({p25:.1f})")
                fig2.add_vline(x=p50, line_dash="dash", line_color="#8B949E",
                               annotation_text=f"Médiane ({p50:.1f})")
                fig2.add_vline(x=p75, line_dash="dot",  line_color="#2EA043",
                               annotation_text=f"P75 ({p75:.1f})")
                fig2.update_layout(
                    title=f"Segmentation percentiles - {col_stat.replace('_',' ').title()}",
                    template="plotly_dark",
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                    showlegend=False,
                    height=380,
                    margin=dict(l=0, r=10, t=40, b=0),
                    xaxis=dict(gridcolor="#21262D"),
                    yaxis=dict(gridcolor="#21262D"),
                )
                st.plotly_chart(fig2, use_container_width=True)
            else:
                st.dataframe(df_filtre[cols_num_vis].describe().round(2), use_container_width=True)
        else:
            st.info("Pas de données numériques.")

# Graphique 3 - Scatter si deux colonnes numériques
if len(cols_num_vis) >= 2:
    st.markdown("**Corrélation entre indicateurs**")
    fig3 = px.scatter(
        df_filtre,
        x=cols_num_vis[0],
        y=cols_num_vis[1],
        color=cols_texte_vis[0] if cols_texte_vis else None,
        hover_name=cols_texte_vis[0] if cols_texte_vis else None,
        size=cols_num_vis[0],
        size_max=35,
        title=f"{cols_num_vis[1].replace('_',' ').title()} vs {cols_num_vis[0].replace('_',' ').title()}",
        color_discrete_sequence=px.colors.qualitative.Set2,
    )
    fig3.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=400,
        margin=dict(l=0, r=0, t=40, b=0),
        xaxis=dict(gridcolor="#21262D"),
        yaxis=dict(gridcolor="#21262D"),
    )
    if not df_filtre[cols_num_vis[1]].dropna().empty:
        moy_y = float(df_filtre[cols_num_vis[1]].mean())
        fig3.add_hline(
            y=moy_y,
            line_dash="dash",
            line_color="#8B949E",
            annotation_text=f"Moyenne {cols_num_vis[1]}: {moy_y:.1f}",
        )
    st.plotly_chart(fig3, use_container_width=True)

st.divider()


# =============================================================================
# SECTION 3 - TABLEAU ET TÉLÉCHARGEMENT
# =============================================================================
with st.expander("📋 Données complètes (cliquez pour afficher/masquer)", expanded=False):
    st.dataframe(df_filtre.reset_index(drop=True), use_container_width=True, height=320)

    col_d1, col_d2 = st.columns(2)
    col_d1.download_button(
        label="📥 Télécharger CSV (filtré)",
        data=df_filtre.to_csv(index=False, encoding="utf-8"),
        file_name=f"{dataset_nom.lower().replace(' ', '_')}_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
        mime="text/csv",
        use_container_width=True,
    )
    col_d2.caption(f"{len(df_filtre)} lignes · {len(df_filtre.columns)} colonnes")

st.divider()


# =============================================================================
# SECTION 4 - CHAT GEMINI AVEC HISTORIQUE MULTI-TOURS
# =============================================================================
st.subheader("💬 Posez vos questions en français")
st.caption("L'assistant analyse les données affichées et répond avec des chiffres précis")

# Boutons rapides
st.markdown("**Questions rapides :**")
qb1, qb2, qb3, qb4 = st.columns(4)

question_rapide = None
if qb1.button("📊 Statistiques générales", use_container_width=True):
    question_rapide = "Donne les statistiques clés de ces données : minimum, maximum, moyenne des indicateurs principaux."
if qb2.button("🔝 Top 3 éléments", use_container_width=True):
    question_rapide = "Quels sont les 3 meilleurs éléments dans ces données selon l'indicateur principal ? Cite les chiffres exacts."
if qb3.button("⚠️ Points critiques", use_container_width=True):
    question_rapide = "Quels sont les 2-3 éléments les plus préoccupants qui nécessitent une attention urgente ?"
if qb4.button("💡 Recommandations", use_container_width=True):
    question_rapide = "Donne 3 recommandations concrètes et chiffrées pour améliorer les résultats."

# Zone de saisie
col_inp, col_btn = st.columns([5, 1])
with col_inp:
    question_saisie = st.text_input(
        "Votre question",
        label_visibility="collapsed",
        placeholder="Ex: Quel district a le plus grand écart à l'objectif ? Pourquoi ?",
        key="chat_input",
    )
with col_btn:
    envoyer = st.button("Envoyer", type="primary", use_container_width=True, key="chat_send")

question_finale = question_rapide or (question_saisie if envoyer and question_saisie else None)

# Traitement
if question_finale:
    with st.spinner("L'assistant analyse vos données..."):
        # Historique des 3 derniers échanges (contexte multi-tours)
        historique_str = ""
        if st.session_state.messages:
            historique_str = "\n\nÉCHANGES PRÉCÉDENTS (contexte) :\n"
            for msg in st.session_state.messages[-3:]:
                historique_str += f"Q: {msg['question']}\nR: {msg['reponse'][:200]}...\n\n"

        # KPI calculés par Pandas (source de vérité pour le prompt)
        kpi_str = json.dumps(
            {k: v for k, v in kpi.items() if not isinstance(v, list) or len(str(v)) < 200},
            ensure_ascii=False,
            indent=2
        )

        prompt = f"""
Tu es un expert analyste de données pour Madagascar.
Tu réponds en français avec des chiffres précis tirés des données.
Tu es concis (maximum 5 phrases) sauf si une analyse détaillée est demandée.

DATASET : {dataset_nom} ({len(df_filtre)} éléments affichés)

KPI CALCULÉS PAR PANDAS (valeurs exactes - source de vérité) :
{kpi_str[:800]}

APERÇU DES DONNÉES ({min(len(df_filtre), 30)} premières lignes) :
{df_filtre.head(30).to_string()}
{historique_str}

QUESTION : {question_finale}

Si la question fait référence à une question précédente ("et pour X ?", "compare avec Y"),
tiens compte du contexte des échanges précédents.
Cite toujours des chiffres exacts issus des données ou des KPI.
"""

        if cles and model_name:
            reponse_texte, succes = appeler_gemini(cles, model_name, prompt)
            source = "gemini" if succes else "local"
        else:
            succes = False
            source = "local"

        if not succes:
            # Fallback local Pandas
            cols_num_fb = df_filtre.select_dtypes(include=["int64", "float64"]).columns.tolist()
            if cols_num_fb:
                col_fb = cols_num_fb[0]
                idx_max = df_filtre[col_fb].idxmax()
                idx_min = df_filtre[col_fb].idxmin()
                cols_text_fb = df_filtre.select_dtypes(include=["object"]).columns.tolist()
                nom_max = df_filtre.loc[idx_max, cols_text_fb[0]] if cols_text_fb else str(idx_max)
                nom_min = df_filtre.loc[idx_min, cols_text_fb[0]] if cols_text_fb else str(idx_min)
                reponse_texte = (
                    f"Analyse Pandas (Gemini indisponible) : "
                    f"Pour '{col_fb}', la valeur maximale est {df_filtre[col_fb].max():,.2f} ({nom_max}) "
                    f"et la minimale est {df_filtre[col_fb].min():,.2f} ({nom_min}). "
                    f"Moyenne : {df_filtre[col_fb].mean():,.2f}. "
                    f"Médiane : {float(np.percentile(df_filtre[col_fb].dropna().values, 50)):,.2f}. "
                    f"Relancez avec Gemini disponible pour une analyse contextuelle approfondie."
                )
            else:
                reponse_texte = (
                    f"Gemini indisponible. {len(df_filtre)} lignes analysées. "
                    f"Colonnes : {', '.join(df_filtre.columns.tolist()[:5])}. "
                    f"Configurez GEMINI_API_KEY dans le fichier .env pour l'analyse IA."
                )

        badge = "🟢 Gemini" if source == "gemini" else "🟡 Pandas local"
        st.session_state.messages.append({
            "question": question_finale,
            "reponse":  reponse_texte,
            "source":   badge,
            "heure":    datetime.now().strftime("%H:%M"),
        })

# Affichage de l'historique
if st.session_state.messages:
    st.markdown('<div class="chat-wrapper">', unsafe_allow_html=True)

    for msg in reversed(st.session_state.messages):
        st.markdown(
            f'<div class="msg-time">{msg["heure"]} · {msg["source"]}</div>'
            f'<div class="msg-user">🙋 {msg["question"]}</div>',
            unsafe_allow_html=True
        )
        st.markdown(
            f'<div class="msg-bot">{msg["reponse"].replace(chr(10), "<br>")}</div>',
            unsafe_allow_html=True
        )

    st.markdown('</div>', unsafe_allow_html=True)

    st.markdown("")
    col_eff, col_exp = st.columns(2)

    if col_eff.button("🗑️ Effacer la conversation", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

    # Export rapport Markdown
    lignes_rapport = [
        f"# Rapport d'analyse - {dataset_nom}\n\n",
        f"Généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')}\n\n",
        f"**Dataset :** {Path(chemin).name} · {len(df)} lignes\n\n",
        "---\n\n",
    ]
    for i, msg in enumerate(st.session_state.messages, 1):
        lignes_rapport.append(f"## Question {i} ({msg['heure']}) - {msg['source']}\n\n")
        lignes_rapport.append(f"**Question :** {msg['question']}\n\n")
        lignes_rapport.append(f"**Réponse :** {msg['reponse']}\n\n")
        lignes_rapport.append("---\n\n")

    col_exp.download_button(
        label="📥 Exporter le rapport",
        data="".join(lignes_rapport),
        file_name=f"rapport_{datetime.now().strftime('%Y%m%d_%H%M')}.md",
        mime="text/markdown",
        use_container_width=True,
    )

st.markdown("---")
st.caption(
    f"🤖 Assistant Analytique Madagascar · Section 4 - Standalone · "
    f"Dataset : {dataset_nom} · {len(df_filtre)} lignes · "
    f"Gemini : {'actif' if cles else 'inactif'}"
)