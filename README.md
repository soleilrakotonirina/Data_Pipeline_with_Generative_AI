<div align="center">

# DataSphere Madagascar 2026

### Pipeline complet d'analyse de données avec Generative AI

**DATA → PANDAS → GEN AI → FASTAPI → STREAMLIT**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.35-FF4B4B?style=flat-square&logo=streamlit&logoColor=white)](https://streamlit.io)
[![Gemini](https://img.shields.io/badge/Gemini-2.5--flash-4285F4?style=flat-square&logo=google&logoColor=white)](https://aistudio.google.com)
[![License](https://img.shields.io/badge/License-MIT-f5c842?style=flat-square)](LICENSE)

*Posez des questions en français sur vos données · Obtenez des réponses précises avec chiffres exacts · Sans SQL, sans Excel*

<img src="./assets/DataSphere.png" style="width:100%; border-radius:8px; display:block; margin-top:6px;">
</div>

---

## Présentation

**DataSphere Madagascar** est un système d'analyse de données conversationnel construit pour Madagascar. Il permet à n'importe quel professionnel - économiste, médecin, éducateur, gestionnaire - de **poser des questions en langage naturel** sur ses données et de recevoir des **analyses stratégiques précises**, générées par l'IA et basées sur des calculs Pandas vérifiés.

### Ce que ce projet résout

Avant ce système, analyser des données nécessitait de maîtriser SQL ou Excel. Maintenant :

```
Question : "Quel district a le taux de vaccination le plus faible ?"

Réponse  : "Le district de Morondava (région Menabe) présente le taux le plus
            bas avec 65.3%, soit 29.7 points en dessous de l'objectif OMS (95%)
            et 12.7 points sous la moyenne nationale. Recommandation : ..."
```

### Fonctionnalités clés

| Fonctionnalité | Description |
|---|---|
| **Nettoyage automatique** | Doublons, valeurs manquantes, types incorrects, typos, acronymes |
| **Jointure automatique** | Excel multi-tables → table jointe enrichie avec libellés |
| **KPI universels** | Détection automatique du domaine et calcul des indicateurs clés |
| **Analyse Gemini** | Interprétation contextuelle avec chiffres exacts (rotation de 10 clés) |
| **Cache Markdown** | Rapports générés une seule fois, refreshs instantanés sans Gemini |
| **API REST** | 10 routes FastAPI documentées, JSON valide, CORS activé |
| **Dashboard interactif** | Graphiques Plotly, filtres sidebar, chat IA, export CSV/Markdown |
| **Chat conversationnel** | Historique multi-tours, questions rapides, export de session |

---

## Architecture du projet

```
Projet-Final-Data-Analysis-2026/
│
├── 📁 data/                           ← Datasets nettoyés (CSV prêts à l'emploi)
│
├── 📁 data_cleaner/
│   └── S1_nettoyage.py                ← Pipeline de nettoyage v17 (Pandas + NumPy)
│                                         • Suppression doublons, valeurs manquantes
│                                         • Correction typos (fuzzy matching)
│                                         • Détection et jointure automatique multi-tables
│                                         • Génère data_structure/ + exports/
│
├── 📁 data_structure/                 ← Données nettoyées organisées par fichier source
│   └── [nom_fichier]/
│       ├── core_data/                 ← Tables individuelles nettoyées
│       │   ├── [fichier]_Etudiants.csv
│       │   ├── [fichier]_Cours.csv
│       │   └── ...
│       └── mapping_tables/            ← Table jointe (dataset principal)
│           └── [fichier]_JOINTE.csv   ← ★ Fait + toutes les dimensions réunies
│
├── 📁 api/                            ← Backend FastAPI
│   ├── __init__.py
│   ├── main.py                        ← Point d'entrée (CORS, config, port 8006)
│   ├── routes.py                      ← 10 routes GET documentées
│   ├── kpi_engine.py                  ← Calculs KPI Pandas + NumPy (source de vérité)
│   ├── gemini_service.py              ← SDK google-genai, rotation 10 clés, fallback local
│   └── reporting_engine.py            ← Génération/lecture des rapports Markdown
│
├── 📁 dashboard/                      ← Frontend Streamlit
│   ├── __init__.py
│   ├── app.py                         ← Dashboard connecté à l'API (v18 - cache Markdown)
│   ├── assistant_complet.py           ← Assistant autonome tout-en-un (sans API)
│   ├── styles/
│   │   └── theme.css                  ← Thème dark DataSphere
│   └── utils/
│       └── css_loader.py              ← Chargeur de CSS
│
├── 📁 Reporting/                      ← Cache Markdown (généré une seule fois par Gemini)
│   └── [fichier_source]/
│       └── [nom_table]/
│           ├── configuration.md       ← Config graphique (JSON embarqué)
│           ├── KPI_report.md          ← Indicateurs clés (JSON embarqué)
│           ├── Visualisations_report.md ← Données précalculées pour les graphiques
│           └── Classement_report.md   ← Top N (JSON embarqué)
│
├── 📁 notebooks/                      ← Exploration et prototypage (Jupyter)
│
├── 📁 exports/                        ← Rapports de nettoyage générés automatiquement
│   └── .gitkeep
│
├── 📁 tests/
│   ├── __init__.py
│   └── test_api.py                    ← Tests des routes API (pytest + httpx)
│
├── .env                               ← 🔒 Clés API Gemini (NE PAS PARTAGER)
├── .env.example                       ← Modèle de configuration
├── .gitignore
├── requirements.txt                   ← Dépendances Python
└── README.md                          ← Ce fichier
```

### Exemple de structure Reporting/

```
Reporting/
├── Donnees_Universitaires_4Tables/
│   ├── Table_Complete_Jointe/
│   │   ├── configuration.md
│   │   ├── KPI_report.md
│   │   ├── Visualisations_report.md
│   │   └── Classement_report.md
│   ├── Inscriptions/
│   │   └── ...
│   ├── Etudiants/
│   │   └── ...
│   ├── Cours/
│   │   └── ...
│   └── Enseignants/
│       └── ...
└── Exportations_Madagascar/
    └── Exportations_Madagascar/
        ├── configuration.md
        ├── KPI_report.md
        ├── Visualisations_report.md
        └── Classement_report.md
```

---

## 🔄 Pipeline complet

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        LE PIPELINE COMPLET                                  │
│                                                                             │
│  ┌──────────────────────────┐                                               │
│  │          DATA            │  CSV / Excel (brut, multi-feuilles OK)        │
│  │  exportations.xlsx       │                                               │
│  │  Donnees_Univ_4Tables    │                                               │
│  └──────────┬───────────────┘                                               │
│             │                                                               │
│             │  python data_cleaner/S1_nettoyage.py                          │
│             ▼                                                               │
│  ┌──────────────────────────┐                                               │
│  │   PANDAS + NUMPY (v17)   │  • drop_duplicates(), fillna(médiane)         │
│  │   Nettoyage + Jointure   │  • fuzzy matching typos                       │
│  │   → data_structure/      │  • jointure automatique FK→PK                 │
│  │   → [fichier]_JOINTE.csv │  • np.clip(), np.percentile(), np.where()     │
│  └──────────┬───────────────┘                                               │
│             │                                                               │
│             │  uvicorn api.main:app --port 8006                             │
│             ▼                                                               │
│  ┌──────────────────────────┐                                               │
│  │        FASTAPI           │  Détection domaine (Gemini) → KPI (Pandas)    │
│  │  /kpi  /analyse          │  Rotation de 10 clés API + fallback local     │
│  │  /reporting/generate     │  ★ Génère les 4 MD une seule fois             │
│  │  /reporting/read         │  Lit les MD en cache (instantané)             │
│  └──────────┬───────────────┘                                               │
│             │                                                               │
│             │  Priorité 1 : Reporting/*.md (zéro Gemini)                    │
│             │  Priorité 2 : API /graphique-config (Gemini si nécessaire)    │
│             ▼                                                               │
│  ┌──────────────────────────┐                                               │
│  │       STREAMLIT          │  Dashboard DataSphere (thème dark)            │
│  │  Cache Markdown       │  Badge vert = refresh instantané              │
│  │  KPI + Graphiques     │  🔴 Live = Gemini actif au refresh            │
│  │  Chat IA              │  Sidebar : Générer / Regénérer le rapport      │
│  └──────────────────────────┘                                               │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Le système de cache Markdown (innovation clé)

```
SANS CACHE (comportement par défaut sans Reporting/) :
  Chaque refresh Streamlit → appel Gemini → 20-60s d'attente → tokens consommés

AVEC CACHE (après "Générer le rapport") :
  1ère fois   → Gemini appelé 1 seule fois → 4 fichiers .md créés dans Reporting/
  Ensuite     → Streamlit lit les .md directement → refresh < 1 seconde
  Modifier    → Éditer les .md manuellement → effet immédiat
  Regénérer   → Clic "Regénérer" si les données CSV ont changé
```

---

## Installation

### Prérequis

- Python 3.10 ou supérieur
- Une clé API Gemini gratuite ([aistudio.google.com](https://aistudio.google.com))

### 1. Cloner le dépôt

```bash
git clone https://github.com/votre-compte/Projet-Final-Data-Analysis-2026.git
cd Projet-Final-Data-Analysis-2026
```

### 2. Créer et activer l'environnement virtuel

```bash
python -m venv venv

# macOS / Linux
source venv/bin/activate

# Windows (PowerShell)
venv\Scripts\activate

# ✓ Vous devez voir (venv) au début de la ligne
```

### 3. Installer les dépendances

```bash
pip install -r requirements.txt
```

### 4. Configurer les clés API

```bash
cp .env.example .env
```

Ouvrez `.env` et renseignez au minimum une clé :

```env
GEMINI_API_KEY=AIzaSyVotreVraieCleCopieeIci

# Optionnel : clés de rotation (jusqu'à 10) pour éviter les limites de quota
GEMINI_API_KEY_2=AIzaSy...
GEMINI_API_KEY_3=AIzaSy...

GEMINI_MODEL=gemini-2.5-flash
API_PORT=8006
```

### 5. Préparer les données

Placez vos fichiers CSV ou Excel dans le dossier racine ou dans `data/`, puis lancez le nettoyage :

```bash
python data_cleaner/S1_nettoyage.py
```

Entrez le nom de votre fichier quand demandé. Le script crée automatiquement `data_structure/` avec les données nettoyées.

---

## Démarrage

### Option A - Assistant tout-en-un (recommandé pour commencer)

Un seul terminal, aucune API requise :

```bash
streamlit run dashboard/assistant_complet.py
```

→ Ouvrez [http://localhost:8501](http://localhost:8501)

### Option B - Pipeline complet FastAPI + Streamlit

**Terminal 1 - API :**

```bash
uvicorn api.main:app --reload --port 8006
```

→ API sur [http://localhost:8006](http://localhost:8006)  
→ Documentation interactive sur [http://localhost:8006/docs](http://localhost:8006/docs)

**Terminal 2 - Dashboard :**

```bash
streamlit run dashboard/app.py
```

→ Dashboard sur [http://localhost:8501](http://localhost:8501)

### Générer le cache Markdown (première utilisation)

Une fois le dashboard ouvert, dans la **sidebar** :
1. Sélectionnez votre dataset
2. Cliquez **Générer le rapport** → Gemini est appelé une seule fois
3. Le badge passe à **Cache actif** → tous les refreshs suivants sont instantanés

---

## Routes API

| Méthode | Route | Description |
|---|---|---|
| `GET` | `/` | Santé de l'API + liste des datasets groupés |
| `GET` | `/datasets` | Tous les CSV disponibles avec métadonnées |
| `GET` | `/donnees?dataset=NOM` | Données brutes (JSON, max 5000 lignes) |
| `GET` | `/kpi?dataset=NOM` | KPI calculés Pandas + NumPy |
| `GET` | `/detecter?dataset=NOM` | Plan de détection Gemini |
| `GET` | `/graphique-config?dataset=NOM` | Configuration graphique validée |
| `GET` | `/top/{n}?dataset=NOM` | Top N éléments par valeur |
| `GET` | `/categorie/{valeur}?dataset=NOM` | Filtrage par catégorie |
| `GET` | `/analyse?question=...&dataset=NOM` | Question en langage naturel → Gemini |
| `GET` | `/rapport?dataset=NOM` | Rapport complet (KPI + interprétation) |
| `GET` | `/reporting/status` | État des caches Markdown |
| `GET` | `/reporting/generate?dataset=NOM` | Génère les 4 fichiers MD (Gemini 1×) |
| `GET` | `/reporting/generate-all` | Génère pour tous les datasets sans cache |
| `GET` | `/reporting/read?dataset=NOM&fichier=kpi` | Lit un fichier MD en cache |

**Exemples :**

```bash
curl http://localhost:8006/kpi?dataset=exportations_madagascar
curl http://localhost:8006/top/5?dataset=exportations_madagascar
curl "http://localhost:8006/analyse?question=Quel+secteur+booster+en+2025&dataset=exportations_madagascar"
curl http://localhost:8006/reporting/generate?dataset=exportations_madagascar
```

---

## Datasets inclus

### `exportations_madagascar.csv`

Exportations malgaches 2023 par produit et secteur.

| Colonne | Type | Description |
|---|---|---|
| Produit | texte | Nom du produit exporté |
| Categorie | texte | Agriculture / Mines / Industrie / Pêche |
| Valeur_export_million_USD | décimal | Valeur en millions USD |
| Variation_annuelle_pct | décimal | Croissance annuelle (%) |
| Region_principale | texte | Région malgache productrice |

### `districts_sante_madagascar.csv`

Indicateurs de santé publique par district.

| Colonne | Type | Description |
|---|---|---|
| District / Region | texte | Localisation administrative |
| Population | entier | Population totale |
| Consultations | entier | Consultations annuelles |
| Taux_vaccination_pct | décimal | Taux de vaccination (%) |
| Medecins | entier | Nombre de médecins |
| Taux_mortalite_infantile | décimal | Mortalité pour 1 000 naissances |

### `education_madagascar.csv`

Résultats scolaires par région.

| Colonne | Type | Description |
|---|---|---|
| Region | texte | Région administrative |
| Eleves / Enseignants | entier | Effectifs |
| Taux_reussite_CEPE | décimal | Réussite au CEPE (%) |
| Taux_scolarisation | décimal | Scolarisation (%) |
| Taux_abandon | décimal | Abandon scolaire (%) |

### `pme_marketing.csv`

Performance commerciale d'une PME artisanale malgache.

| Colonne | Type | Description |
|---|---|---|
| Produit / Categorie | texte | Identification du produit |
| Ventes_Q1 / Ventes_Q2 | entier | Unités vendues par trimestre |
| Prix_unitaire_AR | entier | Prix en Ariary |
| Cout_unitaire_AR | entier | Coût en Ariary |
| Clients_nouveaux / perdus | entier | Mouvement clientèle |

---

## KPI calculés automatiquement

Le moteur KPI (`kpi_engine.py`) détecte le domaine via Gemini et calcule les indicateurs adaptés avec Pandas + NumPy.

### Détection des colonnes (v6 - sans faux positifs)

| Type | Règle | Exclusion des graphiques |
|---|---|---|
| **Temporelle** | Nom `annee_*`, `date_*` + plage 1900-2100, ≤130 valeurs uniques | ✅ Exclue des axes Y |
| **ID technique** | Préfixe `id_`, `fk_`, séquence consécutive | ✅ Exclue des axes X |
| **Contact** | `email`, `tel`, `adresse`, `url` | ✅ Exclue des graphiques |
| **Valeur KPI** | Numérique avec variance, non-ID, non-temporelle | ➡️ Axe Y des graphiques |
| **Entité libellé** | Texte, ≤80 valeurs uniques, non-ID | ➡️ Axe X des graphiques |

### KPI calculés par domaine

**Économie / Exportations**
- Total, moyenne, médiane des exports (M$)
- Indice de concentration Top-3 (%)
- Distribution par secteur et par région
- Évolution temporelle si colonne `annee` présente
- Score de diversification (0-100)

**Santé publique**
- Taux d'utilisation CSB = Consultations / Population × 100
- Médecins pour 10 000 hab. (objectif OMS : 23)
- Écart à l'objectif vaccination OMS (95%)
- Score de performance composite (vaccination 35% + médecins 30% + utilisation 20% + mortalité 15%)

**Éducation**
- Ratio élèves / enseignant (seuil UNESCO : 40)
- Score de performance = réussite 40% + scolarisation 40% + (100 - abandon) 20%
- Classement régional

**Gestion PME**
- Taux de marge brute = (Prix - Coût) / Prix × 100
- Croissance Q1 → Q2 (%)
- Taux de rétention clients
- CA total et par catégorie

---

## Technologies utilisées

| Outil | Version | Rôle dans le pipeline |
|---|---|---|
| **Python** | 3.10+ | Langage principal |
| **Pandas** | ≥ 2.2.3 | Chargement, nettoyage, calcul KPI (source de vérité) |
| **NumPy** | ≥ 2.0.0 | `clip()`, `percentile()`, `where()`, `select()`, `inf/nan` |
| **google-genai** | ≥ 1.0 | SDK Gemini - détection domaine, interprétation KPI, chat |
| **FastAPI** | ≥ 0.111 | API REST - 14 routes documentées, JSON, CORS |
| **Uvicorn** | ≥ 0.30.1 | Serveur ASGI pour FastAPI |
| **Streamlit** | ≥ 1.35 | Dashboard web - métriques, graphiques, filtres, chat |
| **Plotly** | ≥ 5.22 | Graphiques interactifs (barres, pie, scatter, line) |
| **python-dotenv** | ≥ 1.0.1 | Gestion sécurisée des clés API |
| **thefuzz** | ≥ 0.22.1 | Correction fuzzy des typos dans le nettoyage |
| **openpyxl** | ≥ 3.1.3 | Lecture des fichiers Excel multi-feuilles |
| **pytest + httpx** | ≥ 8.2.2 | Tests des routes API |

---

## Sécurité

- Le fichier `.env` contient vos clés API - **ne jamais le committer, ne jamais le partager**
- Le `.gitignore` l'exclut automatiquement
- Utilisez `.env.example` comme référence pour les collaborateurs
- Les clés exposées dans un dépôt public peuvent être désactivées par Google sans préavis

---

## Dépannage

| Problème | Cause probable | Solution |
|---|---|---|
| `ModuleNotFoundError` | Venv non activé | Vérifiez `(venv)` visible, relancez `pip install -r requirements.txt` |
| `Clé API introuvable` | Fichier `.env` absent ou mal renseigné | Vérifiez que `.env` contient `GEMINI_API_KEY=AIzaSy...` |
| `API non disponible` | FastAPI non démarré | Lancez `uvicorn api.main:app --reload --port 8006` dans un terminal séparé |
| `Quota Gemini 429` | Limite de 15 req/min dépassée | Attendez 60s ou ajoutez des clés `GEMINI_API_KEY_2`, `_3`... |
| `FileNotFoundError CSV` | Mauvais dossier de lancement | Lancez Streamlit depuis la racine du projet |
| `could not convert string to float` | Colonne date en string | Correction v17 - assurez-vous d'utiliser `app.py` v18 |
| `422 Unprocessable Entity` | Table de fait sans libellé | Utilisez la table `_JOINTE` plutôt que la table de fait brute |
| `Dates affichées 1970` | ID séquentiel détecté comme timestamp | Correction v6 - assurez-vous d'utiliser `kpi_engine.py` v6 |

---

## Résumé des fichiers clés

```
POUR DÉMARRER          → requirements.txt + .env.example
POUR NETTOYER          → data_cleaner/S1_nettoyage.py
POUR L'API             → api/main.py + api/routes.py
POUR LES KPI           → api/kpi_engine.py
POUR LE CACHE          → api/reporting_engine.py
POUR LE DASHBOARD      → dashboard/app.py
POUR TOUT-EN-UN        → dashboard/assistant_complet.py
POUR LES TESTS         → tests/test_api.py
```

---

## Auteur

Projet réalisé dans le cadre du **Chapitre 2 - Data Analysis avec Generative AI**  
Formation Madagascar · 2026

---

<div align="center">

*Pipeline : DATA → PANDAS + NUMPY → GEMINI SDK → FASTAPI → STREAMLIT*

**DataSphere Madagascar 2026**

</div>