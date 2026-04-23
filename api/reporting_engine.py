# =============================================================================
# api/reporting_engine.py  -  v1
#
# RÔLE :
#   Moteur de génération et de lecture des rapports Markdown.
#   Une fois les rapports générés, le dashboard Streamlit les lit
#   directement sans jamais rappeler Gemini.
#
# STRUCTURE DE SORTIE :
#   Reporting/
#     [fichier_source]/
#       [nom_table]/
#         configuration.md      ← config graphique (JSON embarqué)
#         KPI_report.md         ← indicateurs clés (JSON embarqué)
#         Visualisations_report.md  ← config visualisations (JSON embarqué)
#         Classement_report.md  ← top N (JSON embarqué)
#
# FORMAT DES FICHIERS :
#   Chaque fichier Markdown contient un bloc JSON entre balises
#   ```json\n...\n``` pour être lisible ET exploitable programmatiquement.
#
# USAGE :
#   from api.reporting_engine import (
#       rapport_existe, sauvegarder_rapports,
#       lire_configuration, lire_kpi_report,
#       lire_visualisations_report, lire_classement_report,
#   )
# =============================================================================

import json
import re
import math
import os
import sys
from pathlib import Path
from datetime import datetime
from typing import Optional

import pandas as pd
import numpy as np

RACINE_PROJET = Path(__file__).resolve().parent.parent
REPORTING_DIR = RACINE_PROJET / "Reporting"

# Noms des 4 fichiers Markdown par table
FICHIERS_MD = {
    "configuration":    "configuration.md",
    "kpi":              "KPI_report.md",
    "visualisations":   "Visualisations_report.md",
    "classement":       "Classement_report.md",
}

# =============================================================================
# UTILITAIRES
# =============================================================================

def _sanitize(obj):
    """Rend un objet JSON-sérialisable (élimine NaN, inf, numpy types)."""
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else round(obj, 4)
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else round(v, 4)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, pd.Timestamp):
        return str(obj)
    return obj


def _slug_table(dataset_stem: str, fichier_source: str) -> str:
    """
    Retourne le slug de la table pour le nom de dossier.
    Ex:
      dataset_stem   = "Donnees_Universitaires_4Tables_JOINTE"
      fichier_source = "Donnees_Universitaires_4Tables"
      → "Table_Complete_Jointe"

      dataset_stem   = "Donnees_Universitaires_4Tables_Inscriptions"
      fichier_source = "Donnees_Universitaires_4Tables"
      → "Inscriptions"

      dataset_stem   = "exportations_madagascar"
      fichier_source = "exportations_madagascar"
      → "exportations_madagascar"
    """
    stem = dataset_stem.strip()
    src  = (fichier_source or "").strip()

    # Cas jointe
    if stem.upper().endswith("_JOINTE"):
        return "Table_Complete_Jointe"

    # Enlever le préfixe source pour ne garder que le suffixe (nom de la table)
    if src and src != stem and stem.startswith(src):
        suffixe = stem[len(src):].lstrip("_- ")
        if suffixe:
            return suffixe.replace(" ", "_").strip("_")

    # Dataset standalone : utiliser le stem entier
    return stem.replace(" ", "_")


# =============================================================================
# CHEMINS
# =============================================================================

def get_reporting_dir(dataset_stem: str, fichier_source: str) -> Path:
    """
    Retourne le dossier Markdown pour ce dataset.
    Crée le dossier s'il n'existe pas.

    Exemple :
        Reporting/Donnees_Universitaires_4Tables/Inscriptions/
        Reporting/exportations_madagascar/exportations_madagascar/
    """
    src_slug   = (fichier_source or dataset_stem).replace(" ", "_")
    table_slug = _slug_table(dataset_stem, fichier_source)

    chemin = REPORTING_DIR / src_slug / table_slug
    chemin.mkdir(parents=True, exist_ok=True)
    return chemin


def get_fichier_path(dataset_stem: str, fichier_source: str, cle: str) -> Path:
    """Retourne le chemin complet d'un fichier MD."""
    d = get_reporting_dir(dataset_stem, fichier_source)
    return d / FICHIERS_MD[cle]


# =============================================================================
# EXISTENCE / STATUS
# =============================================================================

def rapport_existe(dataset_stem: str, fichier_source: str) -> bool:
    """Retourne True si les 4 fichiers MD existent."""
    for cle in FICHIERS_MD:
        p = get_fichier_path(dataset_stem, fichier_source, cle)
        if not p.exists():
            return False
    return True


def statut_rapports(dataset_stem: str, fichier_source: str) -> dict:
    """Retourne le statut détaillé des 4 fichiers MD."""
    d = get_reporting_dir(dataset_stem, fichier_source)
    statut = {
        "dataset":        dataset_stem,
        "fichier_source": fichier_source,
        "dossier":        str(d),
        "complet":        True,
        "fichiers":       {},
    }
    for cle, nom in FICHIERS_MD.items():
        p = d / nom
        existe = p.exists()
        statut["fichiers"][cle] = {
            "nom":        nom,
            "existe":     existe,
            "chemin":     str(p),
            "taille":     p.stat().st_size if existe else 0,
            "modifie_le": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S") if existe else None,
        }
        if not existe:
            statut["complet"] = False
    return statut


# =============================================================================
# ÉCRITURE DES FICHIERS MARKDOWN
# =============================================================================

def _md_with_json(titre: str, description: str, donnees: dict, meta: dict = None) -> str:
    """
    Génère le contenu Markdown d'un rapport.
    Le JSON est embarqué entre balises ```json pour extraction programmatique.
    """
    date_gen = datetime.now().strftime("%d/%m/%Y à %H:%M:%S")
    meta_txt = ""
    if meta:
        meta_txt = "\n".join(f"- **{k}** : {v}" for k, v in meta.items())
        meta_txt = f"\n## Métadonnées\n\n{meta_txt}\n"

    json_str = json.dumps(_sanitize(donnees), indent=2, ensure_ascii=False, default=str)

    return f"""# {titre}

> {description}

*Généré le {date_gen} - Ce fichier est lu automatiquement par le dashboard.*
*Modifiez les valeurs dans le bloc JSON pour personnaliser l'affichage.*
{meta_txt}
## Données

```json
{json_str}
```

---
*Pipeline : DATA → PANDAS → GEN AI → FASTAPI → STREAMLIT*
"""


def sauvegarder_configuration(
    dataset_stem: str,
    fichier_source: str,
    cfg: dict,
) -> Path:
    """Sauvegarde le fichier configuration.md."""
    p = get_fichier_path(dataset_stem, fichier_source, "configuration")

    meta = {
        "Dataset":       dataset_stem,
        "Domaine":       cfg.get("domaine_label", "?"),
        "Type table":    cfg.get("type_local", cfg.get("type_table", "standalone")),
        "Colonne valeur": cfg.get("graphique", {}).get("col_y", "-"),
        "Colonne libellé": cfg.get("graphique", {}).get("col_x", "-"),
    }
    contenu = _md_with_json(
        titre=f"Configuration graphique - {dataset_stem}",
        description="Paramètres de détection Gemini pour les graphiques du dashboard.",
        donnees=cfg,
        meta=meta,
    )
    p.write_text(contenu, encoding="utf-8")
    return p


def sauvegarder_kpi(
    dataset_stem: str,
    fichier_source: str,
    kpi_data: dict,
) -> Path:
    """Sauvegarde le fichier KPI_report.md."""
    p = get_fichier_path(dataset_stem, fichier_source, "kpi")

    kpi = kpi_data.get("kpi", {})
    meta = {
        "Dataset":          dataset_stem,
        "Domaine":          kpi_data.get("domaine_label", "?"),
        "Nb enregistrements": kpi.get("nb_enregistrements", "?"),
        "Score global":     f"{kpi.get('score_global', 0)}/100",
        "Source détection": kpi_data.get("source_detection", "?"),
    }
    contenu = _md_with_json(
        titre=f"Rapport KPI - {dataset_stem}",
        description="Indicateurs clés calculés par Pandas + NumPy (source de vérité).",
        donnees=kpi_data,
        meta=meta,
    )
    p.write_text(contenu, encoding="utf-8")
    return p


def sauvegarder_visualisations(
    dataset_stem: str,
    fichier_source: str,
    cfg: dict,
    df_sample: pd.DataFrame,
) -> Path:
    """
    Sauvegarde le fichier Visualisations_report.md.
    Inclut la config graphique + un échantillon de données pour les graphiques.
    """
    p = get_fichier_path(dataset_stem, fichier_source, "visualisations")

    # Extraire les configs graphiques
    g_cfg = cfg.get("graphique", {})
    sel   = cfg.get("selecteurs", {})

    # Calculer les données de visualisation depuis df_sample
    col_y   = g_cfg.get("col_y")
    col_x   = g_cfg.get("col_x")
    col_cat = g_cfg.get("col_couleur")

    viz_data: dict = {
        "config_graphique":    g_cfg,
        "selecteurs":          sel,
        "domaine_label":       cfg.get("domaine_label", "?"),
        "unite":               cfg.get("unite", ""),
        "type_table":          cfg.get("type_table", cfg.get("type_local", "standalone")),
        "mode_count":          g_cfg.get("mode_count", False),
        "labels":              cfg.get("labels", {}),
        "distributions":       {},
        "top20_par_valeur":    [],
        "repartition_categorie": [],
    }

    if not df_sample.empty:
        # Distribution par colonne catégorielle (top 20)
        for c in df_sample.select_dtypes(include=["object"]).columns:
            if df_sample[c].nunique() <= 50:
                vc = df_sample[c].value_counts().head(20)
                viz_data["distributions"][c] = [
                    {c: k, "nb": int(v), "pct": round(v / len(df_sample) * 100, 1)}
                    for k, v in vc.items()
                ]

        # Top 20 par valeur
        if col_y and col_x and col_y in df_sample.columns and col_x in df_sample.columns:
            total = float(df_sample[col_y].sum())
            df_top = (
                df_sample.groupby(col_x)[col_y].sum()
                .reset_index()
                .sort_values(col_y, ascending=False)
                .head(20)
            )
            df_top["part_pct"] = (df_top[col_y] / total * 100).round(1).clip(0, 100) if total > 0 else 0
            viz_data["top20_par_valeur"] = df_top.to_dict("records")

        # Répartition par catégorie
        if col_cat and col_cat in df_sample.columns and col_y and col_y in df_sample.columns:
            total_cat = float(df_sample[col_y].sum())
            df_cat = (
                df_sample.groupby(col_cat)[col_y].sum()
                .reset_index()
                .sort_values(col_y, ascending=False)
            )
            df_cat["part_pct"] = (df_cat[col_y] / total_cat * 100).round(1).clip(0, 100) if total_cat > 0 else 0
            viz_data["repartition_categorie"] = df_cat.to_dict("records")

    meta = {
        "Dataset":         dataset_stem,
        "Colonne valeur":  col_y or "-",
        "Colonne libellé": col_x or "-",
        "Colonne couleur": col_cat or "-",
    }
    contenu = _md_with_json(
        titre=f"Rapport Visualisations - {dataset_stem}",
        description="Données précalculées pour les graphiques du dashboard.",
        donnees=viz_data,
        meta=meta,
    )
    p.write_text(contenu, encoding="utf-8")
    return p


def sauvegarder_classement(
    dataset_stem: str,
    fichier_source: str,
    top_data_5: dict,
    top_data_10: dict,
    kpi_data: dict,
) -> Path:
    """Sauvegarde le fichier Classement_report.md."""
    p = get_fichier_path(dataset_stem, fichier_source, "classement")

    donnees = {
        "top5":         top_data_5,
        "top10":        top_data_10,
        "domaine_label": kpi_data.get("domaine_label", "?"),
        "col_valeur":   top_data_5.get("col_valeur") or top_data_10.get("col_valeur"),
        "col_entite":   top_data_5.get("col_entite") or top_data_10.get("col_entite"),
        "unite":        top_data_5.get("unite") or top_data_10.get("unite") or "",
    }

    meta = {
        "Dataset":    dataset_stem,
        "Colonne":    donnees["col_entite"] or "-",
        "Top 5 calculé":  "oui" if top_data_5.get("top") else "non",
        "Top 10 calculé": "oui" if top_data_10.get("top") else "non",
    }
    contenu = _md_with_json(
        titre=f"Classement - {dataset_stem}",
        description="Top N calculé par Pandas (source de vérité).",
        donnees=donnees,
        meta=meta,
    )
    p.write_text(contenu, encoding="utf-8")
    return p


def sauvegarder_rapports(
    dataset_stem: str,
    fichier_source: str,
    cfg: dict,
    kpi_data: dict,
    top5: dict,
    top10: dict,
    df: pd.DataFrame,
) -> dict:
    """
    Sauvegarde les 4 fichiers MD d'un seul coup.
    Retourne un dict avec les chemins des fichiers créés.
    """
    chemins = {}
    try:
        chemins["configuration"]  = str(sauvegarder_configuration(dataset_stem, fichier_source, cfg))
        chemins["kpi"]            = str(sauvegarder_kpi(dataset_stem, fichier_source, kpi_data))
        chemins["visualisations"] = str(sauvegarder_visualisations(dataset_stem, fichier_source, cfg, df))
        chemins["classement"]     = str(sauvegarder_classement(dataset_stem, fichier_source, top5, top10, kpi_data))
        chemins["succes"]         = True
        chemins["erreur"]         = None
    except Exception as e:
        chemins["succes"] = False
        chemins["erreur"] = str(e)
    return chemins


# =============================================================================
# LECTURE DES FICHIERS MARKDOWN
# =============================================================================

def _extraire_json_md(filepath: Path) -> Optional[dict]:
    """
    Extrait le bloc JSON d'un fichier Markdown.
    Cherche le pattern ```json\n...\n```.
    Retourne None si le fichier n'existe pas ou si le JSON est invalide.
    """
    if not filepath.exists():
        return None
    try:
        contenu = filepath.read_text(encoding="utf-8")
        match = re.search(r"```json\s*\n(.*?)\n```", contenu, re.DOTALL)
        if not match:
            return None
        return json.loads(match.group(1))
    except Exception:
        return None


def lire_configuration(dataset_stem: str, fichier_source: str) -> Optional[dict]:
    """Lit le fichier configuration.md et retourne le dict de config."""
    p = get_fichier_path(dataset_stem, fichier_source, "configuration")
    return _extraire_json_md(p)


def lire_kpi_report(dataset_stem: str, fichier_source: str) -> Optional[dict]:
    """Lit le fichier KPI_report.md et retourne le dict KPI."""
    p = get_fichier_path(dataset_stem, fichier_source, "kpi")
    return _extraire_json_md(p)


def lire_visualisations_report(dataset_stem: str, fichier_source: str) -> Optional[dict]:
    """Lit le fichier Visualisations_report.md et retourne le dict de visualisations."""
    p = get_fichier_path(dataset_stem, fichier_source, "visualisations")
    return _extraire_json_md(p)


def lire_classement_report(dataset_stem: str, fichier_source: str) -> Optional[dict]:
    """Lit le fichier Classement_report.md et retourne le dict de classement."""
    p = get_fichier_path(dataset_stem, fichier_source, "classement")
    return _extraire_json_md(p)


def lire_tous_rapports(dataset_stem: str, fichier_source: str) -> dict:
    """
    Lit les 4 fichiers MD et retourne un dict consolidé.
    Les valeurs sont None si le fichier n'existe pas.
    """
    return {
        "configuration":  lire_configuration(dataset_stem, fichier_source),
        "kpi":            lire_kpi_report(dataset_stem, fichier_source),
        "visualisations": lire_visualisations_report(dataset_stem, fichier_source),
        "classement":     lire_classement_report(dataset_stem, fichier_source),
        "complet":        rapport_existe(dataset_stem, fichier_source),
        "statut":         statut_rapports(dataset_stem, fichier_source),
    }


# =============================================================================
# LISTE DE TOUS LES RAPPORTS
# =============================================================================

def lister_tous_statuts(datasets_info: list) -> list:
    """
    Retourne le statut des rapports pour tous les datasets.
    datasets_info = liste de dicts avec "dataset" et "fichier_source".
    """
    result = []
    for ds in datasets_info:
        stem = ds.get("dataset", "")
        src  = ds.get("fichier_source", stem)
        s    = statut_rapports(stem, src)
        s["type_local"]  = ds.get("type_local", "standalone")
        s["nb_lignes"]   = ds.get("nb_lignes", "?")
        result.append(s)
    return result


def datasets_sans_rapport(datasets_info: list) -> list:
    """Retourne la liste des datasets qui n'ont pas encore de rapport complet."""
    return [
        ds for ds in datasets_info
        if not rapport_existe(ds.get("dataset", ""), ds.get("fichier_source", ds.get("dataset", "")))
    ]