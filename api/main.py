# =============================================================================
# api/main.py  -  Section 4  (FastAPI - point d'entrée)
# Pipeline : CSV propre → KPI → Gemini → FastAPI → Streamlit
#
# Aucune modification nécessaire ici.
# Les corrections de chemin sont dans api/routes.py et api/kpi_engine.py
#
# DÉMARRER AVEC :
#   uvicorn api.main:app --reload --port 8006
#
# TESTER :
#   http://localhost:8006/          ← santé + liste datasets
#   http://localhost:8006/docs      ← documentation interactive
#   http://localhost:8006/datasets  ← tous les CSV disponibles
# =============================================================================

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from pathlib import Path
import os

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

app = FastAPI(
    title="API Analyse Madagascar",
    description="""
## Pipeline DATA → PANDAS → GEN AI → FASTAPI → STREAMLIT

Service d'analyse de données malgaches avec interprétation par IA (Gemini).

### Découverte automatique des datasets
Les CSV dans `data_structure/` et **tous ses sous-dossiers** sont détectés automatiquement.

Après `python data_cleaner/S1_nettoyage.py`, les datasets disponibles sont :
- `exportations_madagascar`
- `Donnees_Universitaires_4Tables_Etudiants`
- `Donnees_Universitaires_4Tables_Cours`
- `Donnees_Universitaires_4Tables_Enseignants`
- `Donnees_Universitaires_4Tables_Inscriptions`

Consultez `GET /datasets` pour la liste complète.

### Sections du cours
- **Section 1** - Nettoyage (data_cleaner/S1_nettoyage.py)
- **Section 2** - SDK Gemini (api/gemini_service.py)
- **Section 3** - KPI (api/kpi_engine.py)
- **Section 4** - FastAPI + Streamlit ← vous êtes ici
""",
    version="3.0.0",
)

# =============================================================================
# CORS - AUTORISER STREAMLIT À APPELER L'API
# =============================================================================
# CORS = Cross-Origin Resource Sharing
# Streamlit tourne sur le port 8501, FastAPI sur le port 8006.
# Sans CORS, le navigateur bloque les requêtes entre les deux.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],      # * = accepter toutes les origines
    allow_credentials=True,
    allow_methods=["*"],      # GET, POST, PUT, DELETE...
    allow_headers=["*"],
)



# =============================================================================
# ENREGISTRER LES ROUTES
# =============================================================================
# On importe les routes APRÈS avoir créé l'app pour éviter les imports circulaires
from api.routes import router  # noqa: E402

app.include_router(router)


# =============================================================================
# POINT D'ENTRÉE (exécution directe : python api/main.py)
# =============================================================================
if __name__ == "__main__":
    import uvicorn

    host = os.getenv("API_HOST", "localhost")
    port = int(os.getenv("API_PORT", "8006"))

    print(f"\n  API démarrée sur http://{host}:{port}")
    print(f"  Documentation : http://{host}:{port}/docs")
    print(f"  Datasets      : http://{host}:{port}/datasets\n")

    uvicorn.run(
        "api.main:app",
        host=host,
        port=port,
        reload=True,
    )