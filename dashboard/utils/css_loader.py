# =============================================================================
# dashboard/utils/css_loader.py
# Charge un fichier .css externe et l'injecte dans Streamlit via st.markdown()
# =============================================================================

from pathlib import Path
import streamlit as st


def load_css(css_path: str | Path) -> None:
    """
    Charge un fichier CSS et l'injecte dans la page Streamlit.

    Usage dans app.py :
        from utils.css_loader import load_css
        load_css(Path(__file__).parent / "styles" / "theme.css")
    """
    css_file = Path(css_path)
    if not css_file.exists():
        st.warning(f"[css_loader] Fichier CSS introuvable : {css_file}")
        return

    css_content = css_file.read_text(encoding="utf-8")
    st.markdown(f"<style>{css_content}</style>", unsafe_allow_html=True)