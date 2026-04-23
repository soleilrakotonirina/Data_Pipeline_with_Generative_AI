#!/usr/bin/env python3

# ====================================================================
# S1_nettoyage.py - v17
# ====================================================================
# CORRECTIONS v17 :
#   BUG FIX - VALEUR VIDE "0" :
#     Dans gerer_valeurs_manquantes(), le fillna(0) pour les colonnes
#     numériques produisait des "0" visibles dans le dashboard au lieu
#     de laisser les valeurs manquantes pour que verifier_manquants_finaux()
#     les traite correctement avec la médiane.
#     CORRECTION : suppression du fillna(0) dans gerer_valeurs_manquantes()
#     pour les colonnes numériques. Les NaN numériques sont maintenant
#     UNIQUEMENT traités dans verifier_manquants_finaux() avec la médiane.
#
# NOUVEAUTÉ v16 - JOINTURE AUTOMATIQUE + ORGANISATION PAR SOUS-DOSSIERS
#
# Après le nettoyage de toutes les feuilles d'un Excel multi-tables,
# si un schéma relationnel est détecté (table de fait + dimensions),
# la fonction creer_table_jointe() :
#   1. Part de la table de fait nettoyée
#   2. Pour chaque FK → LEFT JOIN sur la dimension correspondante
#   3. Supprime les FK/PK SOURCES (celles de la table fait)
#   4. GARDE les PK des dimensions (pour référence)
#   5. Sauvegarde <stem>_JOINTE.csv dans mapping_tables/
#
# ORGANISATION DES DOSSIERS DE SORTIE :
#   data_structure/<nom_fichier>/
#     core_data/          ← tables individuelles nettoyées (fait + dims)
#     mapping_tables/     ← table jointe (fait + toutes les dims)
#
#   exports/<nom_fichier>/
#     (rapports + schéma)
#
# La table JOINTE est le DATASET PRINCIPAL pour le pipeline API/Dashboard.
# ====================================================================

import os
import sys
import re
from pathlib import Path

import pandas as pd
import numpy as np
import unicodedata

try:
    from thefuzz import fuzz, process as fuzz_process
    FUZZY_OK = True
except ImportError:
    FUZZY_OK = False

# ════════════════════════════════════════════════════════════════
# COULEURS CONSOLE
# ════════════════════════════════════════════════════════════════
VERT  = "\033[92m"
ROUGE = "\033[91m"
JAUNE = "\033[93m"
BLEU  = "\033[94m"
RESET = "\033[0m"
GRAS  = "\033[1m"

# ════════════════════════════════════════════════════════════════
# CONSTANTES
# ════════════════════════════════════════════════════════════════
FUZZY_SEUIL  = 85
CASSE_SEUIL  = 0.20
MAX_ACRONYME = 4
VALEUR_VIDE  = "N/D"

# ════════════════════════════════════════════════════════════════
# UTILITAIRES AFFICHAGE
# ════════════════════════════════════════════════════════════════
def titre(texte: str, largeur: int = 60) -> None:
    print(f"\n{BLEU}{GRAS}{'=' * largeur}{RESET}")
    print(f"{BLEU}{GRAS}  {texte}{RESET}")
    print(f"{BLEU}{GRAS}{'=' * largeur}{RESET}")

def sous_titre(texte: str, largeur: int = 60) -> None:
    print(f"\n{BLEU}{'─' * largeur}{RESET}")
    print(f"{BLEU}  {texte}{RESET}")
    print(f"{BLEU}{'─' * largeur}{RESET}")

def ok(msg: str)   -> None: print(f"  {VERT}✓ {msg}{RESET}")
def warn(msg: str) -> None: print(f"  {JAUNE}⚠ {msg}{RESET}")
def err(msg: str)  -> None: print(f"  {ROUGE}✗ {msg}{RESET}")
def info(msg: str) -> None: print(f"    {msg}")

# ════════════════════════════════════════════════════════════════
# CHARGEMENT .env
# ════════════════════════════════════════════════════════════════
def charger_env() -> dict:
    env = {}
    racine = Path(__file__).resolve().parent.parent
    for candidat in [racine / ".env", Path(__file__).resolve().parent / ".env"]:
        if candidat.exists():
            for ligne in candidat.read_text(encoding="utf-8").splitlines():
                ligne = ligne.strip()
                if ligne and not ligne.startswith("#") and "=" in ligne:
                    k, _, v = ligne.partition("=")
                    env[k.strip()] = v.strip().strip('"').strip("'")
            break
    return env


# ════════════════════════════════════════════════════════════════
# RÉSOLUTION DES CHEMINS SOURCE
# ════════════════════════════════════════════════════════════════
def construire_dossiers_source(env: dict) -> list:
    racine = Path(__file__).resolve().parent.parent
    datasets_dir_env = env.get("DATASETS_DIR", "../../../03_Datasets")
    return [
        racine / "data_structure",
        racine / "data_cleaner",
        (racine / datasets_dir_env).resolve(),
        Path(datasets_dir_env).resolve(),
        racine.parent / "03_Datasets",
        racine.parent.parent / "03_Datasets",
        racine,
    ]


def resoudre_chemin_source(nom: str, dossiers_source: list) -> Path | None:
    p = Path(nom.strip())
    if p.is_absolute() and p.exists():
        return p
    if p.exists():
        return p.resolve()
    for dossier in dossiers_source:
        candidat = dossier / p.name
        if candidat.exists():
            ok(f"Fichier trouvé dans : {candidat}")
            return candidat
    return None


# ════════════════════════════════════════════════════════════════
# UTILITAIRES ID
# ════════════════════════════════════════════════════════════════
def detecter_colonnes_id(df: pd.DataFrame) -> list:
    cols_id = []
    for col in df.columns:
        col_lower = col.lower()
        if any(pattern in col_lower for pattern in ["id_", "_id"]):
            cols_id.append(col)
        elif col_lower in ["code", "code_cours", "numero", "ref", "reference"]:
            cols_id.append(col)
    return cols_id


def generer_id_defaut(col: str, index: int, df: pd.DataFrame) -> str:
    valeurs_existantes = df[col].dropna().astype(str).tolist()
    if not valeurs_existantes:
        return f"ID{index:04d}"
    exemple = valeurs_existantes[0]
    match = re.match(r'^([A-Za-z]+)(\d+)$', exemple)
    if match:
        prefixe = match.group(1)
        longueur = len(match.group(2))
        nums = []
        for v in valeurs_existantes:
            m = re.match(r'^[A-Za-z]+(\d+)$', v)
            if m:
                nums.append(int(m.group(1)))
        max_num = max(nums) if nums else 0
        return f"{prefixe}{(max_num + index):0{longueur}d}"
    return f"{exemple}_GEN{index:04d}"


# ════════════════════════════════════════════════════════════════
# ÉTAPE 0 - CHARGEMENT
# ════════════════════════════════════════════════════════════════
def charger_fichier(chemin: Path) -> dict:
    ext = chemin.suffix.lower()
    if ext in (".csv", ".tsv"):
        sep = "\t" if ext == ".tsv" else ","
        try:
            df = pd.read_csv(chemin, sep=sep, encoding="utf-8-sig")
        except UnicodeDecodeError:
            df = pd.read_csv(chemin, sep=sep, encoding="latin-1")
            warn("Encodage latin-1 utilisé")
        ok(f"CSV chargé - {len(df)} lignes × {len(df.columns)} colonnes")
        return {"feuille_unique": df}
    elif ext in (".xlsx", ".xlsm", ".xls"):
        xl = pd.ExcelFile(chemin)
        feuilles = xl.sheet_names
        if len(feuilles) == 1:
            df = xl.parse(feuilles[0])
            ok(f"Excel mono-feuille '{feuilles[0]}' - {len(df)} lignes × {len(df.columns)} colonnes")
            return {feuilles[0]: df}
        else:
            warn(f"Excel multi-feuilles détecté : {len(feuilles)} feuille(s)")
            info(f"Feuilles : {feuilles}")
            resultat = {}
            for nom_f in feuilles:
                try:
                    df = xl.parse(nom_f)
                    if df.empty:
                        warn(f"  Feuille '{nom_f}' : vide → ignorée")
                        continue
                    ok(f"  Feuille '{nom_f}' : {len(df)} lignes × {len(df.columns)} colonnes")
                    resultat[nom_f] = df
                except Exception as e:
                    warn(f"  Feuille '{nom_f}' impossible à lire : {e}")
            return resultat
    else:
        raise ValueError(f"Format non supporté : {ext}")


# ════════════════════════════════════════════════════════════════
# NOMMAGE ET STRUCTURE DES DOSSIERS v16
# ════════════════════════════════════════════════════════════════
def _stem_propre(chemin: Path) -> str:
    stem = chemin.stem
    for s in ["_dirty", "_sale", "_brut", "_DIRTY", "_SALE", "_BRUT",
              "-dirty", "-sale", "-brut", "-DIRTY", "-SALE", "-BRUT"]:
        stem = stem.replace(s, "")
    return stem


def nom_csv_pour_feuille(chemin_source: Path, nom_feuille: str, mono: bool) -> str:
    base = _stem_propre(chemin_source)
    if mono:
        return f"{base}.csv"
    feuille_safe = re.sub(r'[^\w\-]', '_', nom_feuille).strip('_')
    return f"{base}_{feuille_safe}.csv"


def creer_dossiers_fichier_v16(
    chemin_source: Path,
    chemin_sortie_base: Path,
    chemin_exports_base: Path,
    multi_feuilles: bool = False
) -> tuple:
    """
    v16 - Structure organisée par sous-dossiers.
    """
    stem = _stem_propre(chemin_source)

    if multi_feuilles:
        chemin_data_racine   = chemin_sortie_base  / stem
        chemin_core          = chemin_data_racine  / "core_data"
        chemin_mapping       = chemin_data_racine  / "mapping_tables"
        chemin_exports       = chemin_exports_base / stem

        chemin_core.mkdir(parents=True, exist_ok=True)
        chemin_mapping.mkdir(parents=True, exist_ok=True)
        chemin_exports.mkdir(parents=True, exist_ok=True)

        ok(f"Dossier core_data     : {chemin_core}")
        ok(f"Dossier mapping_tables: {chemin_mapping}")
        ok(f"Dossier exports       : {chemin_exports}")

        return chemin_core, chemin_mapping, chemin_exports
    else:
        chemin_data    = chemin_sortie_base  / stem
        chemin_exports = chemin_exports_base / stem

        chemin_data.mkdir(parents=True, exist_ok=True)
        chemin_exports.mkdir(parents=True, exist_ok=True)

        ok(f"Dossier données  : {chemin_data}")
        ok(f"Dossier exports  : {chemin_exports}")

        return chemin_data, None, chemin_exports


# ════════════════════════════════════════════════════════════════
# ÉTAPE 1 - DIAGNOSTIC
# ════════════════════════════════════════════════════════════════
def diagnostiquer(df: pd.DataFrame, label: str = "") -> dict:
    lab = f"  [{label}]" if label else ""
    titre(f"ÉTAPE 1 - Diagnostic automatique{lab}")
    print(f"\n  {GRAS}Dimensions : {df.shape[0]} lignes × {df.shape[1]} colonnes{RESET}")

    info_diag = {
        "lignes": len(df),
        "colonnes": len(df.columns),
        "manquants": {},
        "doublons": int(df.duplicated().sum()),
        "negatifs": {}
    }

    print(f"\n  {GRAS}Valeurs manquantes :{RESET}")
    total_manquants = 0
    for col in df.columns:
        nb = int(df[col].isnull().sum())
        info_diag["manquants"][col] = nb
        if nb == 0:
            ok(f"{col:<40}: 0")
        else:
            pct = nb / len(df) * 100
            warn(f"{col:<40}: {nb} vide(s)  ({pct:.1f}%)")
            total_manquants += nb

    info(f"→ Total manquants : {total_manquants}")

    print(f"\n  {GRAS}Doublons :{RESET}")
    if info_diag["doublons"] > 0:
        warn(f"{info_diag['doublons']} doublon(s) détecté(s)")
    else:
        ok("Aucun doublon")

    print(f"\n  {GRAS}Valeurs négatives :{RESET}")
    for col in df.select_dtypes(include=[np.number]).columns:
        nb_neg = int((df[col] < 0).sum())
        if nb_neg > 0:
            info_diag["negatifs"][col] = nb_neg
            warn(f"{col:<40}: {nb_neg} négative(s)  (min={df[col].min():.2f})")
        else:
            ok(f"{col:<40}: 0")

    return info_diag


# ════════════════════════════════════════════════════════════════
# ÉTAPE 2 - SUPPRESSION DOUBLONS
# ════════════════════════════════════════════════════════════════
def supprimer_doublons(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    lab = f"  [{label}]" if label else ""
    titre(f"ÉTAPE 2 - Suppression des doublons{lab}")
    avant = len(df)
    df = df.drop_duplicates()
    supprimés = avant - len(df)
    if supprimés > 0:
        ok(f"{supprimés} doublon(s) supprimé(s) → {len(df)} lignes")
    else:
        ok("Aucun doublon")
    return df


# ════════════════════════════════════════════════════════════════
# ÉTAPE 3 - GESTION DES VALEURS MANQUANTES
# ════════════════════════════════════════════════════════════════
def gerer_valeurs_manquantes(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    """
    v17 - CORRECTION BUG VALEUR VIDE "0" :
    
    On ne fait PLUS fillna(0) pour les colonnes numériques ici.
    Les NaN numériques sont traités dans verifier_manquants_finaux()
    avec la médiane, ce qui évite les "0" parasites dans le dashboard.
    
    Seules les colonnes ID et les colonnes texte sont traitées ici.
    """
    lab = f"  [{label}]" if label else ""
    titre(f"ÉTAPE 3 - Gestion des valeurs manquantes{lab}")

    avant = len(df)
    df = df.dropna(how="all")
    lignes_vides = avant - len(df)
    if lignes_vides > 0:
        ok(f"{lignes_vides} ligne(s) entièrement vide(s) supprimée(s)")
    else:
        ok("Aucune ligne entièrement vide")

    cols_id = detecter_colonnes_id(df)
    if cols_id:
        info(f"Colonnes ID détectées : {cols_id}")

    corrections_id  = 0
    corrections_nd  = 0

    for col in df.columns:
        nb_vides = int(df[col].isnull().sum())
        if nb_vides == 0:
            continue

        if col in cols_id:
            # Générer des IDs pour les colonnes ID manquantes
            compteur = 1
            for idx in df[df[col].isnull()].index:
                df.at[idx, col] = generer_id_defaut(col, 9000 + compteur, df)
                compteur += 1
                corrections_id += 1
            ok(f"ID [{col}] : {nb_vides} valeur(s) générée(s)")

        elif df[col].dtype == object or str(df[col].dtype).startswith("string"):
            # Colonnes texte → remplacer par VALEUR_VIDE
            df[col] = df[col].fillna(VALEUR_VIDE)
            corrections_nd += nb_vides
            ok(f"Texte [{col}] : {nb_vides} vide(s) → '{VALEUR_VIDE}'")

        else:
            # CORRECTION v17 : NE PAS faire fillna(0) ici pour les numériques.
            # Les NaN numériques seront traités dans verifier_manquants_finaux()
            # avec la médiane de la colonne (valeur représentative, pas un zéro parasite).
            info(f"Numérique [{col}] : {nb_vides} vide(s) → sera traité par médiane en étape 9")

    return df


# ════════════════════════════════════════════════════════════════
# ÉTAPES 4-10 - NETTOYAGE
# ════════════════════════════════════════════════════════════════
def normaliser_strip(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    titre(f"ÉTAPE 4 - Normalisation de base (strip) [{label}]")
    for col in df.select_dtypes(include="object").columns:
        df[col] = df[col].astype(str).str.strip()
        df[col] = df[col].replace({"": VALEUR_VIDE, "nan": VALEUR_VIDE, "None": VALEUR_VIDE, "NaT": VALEUR_VIDE})
    ok("Strip appliqué sur toutes les colonnes texte")
    return df


def score_casse(s: str) -> int:
    if not isinstance(s, str) or not s.strip():
        return 0
    v = s.strip()
    if v == v.upper() and ' ' not in v and v.isalpha():
        return 5
    if v[0].isupper():
        if any(c.isupper() for c in v[1:]):
            return 4
        if v == v.title() or (v[0].isupper() and v[1:] == v[1:].lower()):
            return 3
    if v == v.lower():
        return 2
    if v == v.upper():
        return 1
    return 0


def forme_dominante(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    titre(f"ÉTAPE 5 - Forme dominante + tiebreaker casse [{label}]")
    total_corrections = 0
    for col in df.select_dtypes(include="object").columns:
        if any(x in col.lower() for x in ["email", "mail", "url", "id_", "_id"]):
            continue
        vals = df[col].dropna()
        vals = vals[vals != VALEUR_VIDE]
        if vals.nunique() > 100:
            continue
        freq = vals.value_counts().to_dict()
        groupes = {}
        for val in freq:
            if isinstance(val, str):
                groupes.setdefault(val.lower().strip(), {})[val] = freq[val]
        corrections_col = {}
        for _, variantes in groupes.items():
            if len(variantes) <= 1:
                continue
            triees = sorted(variantes.items(), key=lambda x: x[1], reverse=True)
            val_plus_freq, freq_max = triees[0]
            reference = val_plus_freq
            score_ref = score_casse(val_plus_freq)
            for val_alt, freq_alt in triees[1:]:
                ecart_pct = (freq_max - freq_alt) / freq_max * 100 if freq_max > 0 else 100
                score_alt = score_casse(val_alt)
                if ecart_pct <= CASSE_SEUIL * 100 and score_alt > score_ref:
                    reference = val_alt
                    score_ref = score_alt
            for val_autre, _ in variantes.items():
                if val_autre != reference:
                    corrections_col[val_autre] = reference
        if corrections_col:
            avant = df[col].copy()
            df[col] = df[col].replace(corrections_col)
            nb = int((avant != df[col]).sum())
            if nb > 0:
                ok(f"[{col}] : {nb} cellule(s) corrigée(s)")
                total_corrections += nb
    if total_corrections == 0:
        ok("Forme dominante : aucun conflit")
    return df


def clustering_fuzzy(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    titre(f"ÉTAPE 6 - Clustering fuzzy [{label}]")
    if not FUZZY_OK:
        warn("thefuzz non disponible")
        return df
    total_corrections = 0
    for col in df.select_dtypes(include="object").columns:
        if any(x in col.lower() for x in ["email", "mail", "url", "date", "id_", "_id"]):
            continue
        valeurs = df[col].dropna()
        valeurs = valeurs[valeurs != VALEUR_VIDE]
        uniques = valeurs.value_counts()
        if len(uniques) < 2 or len(uniques) > 100:
            continue
        vals_triees = list(uniques.index)
        corrections_col = {}
        for val_rare in vals_triees:
            if val_rare in corrections_col:
                continue
            candidats = [v for v in vals_triees if uniques.get(v, 0) > uniques.get(val_rare, 0) and v not in corrections_col]
            if not candidats:
                continue
            meilleur, score = fuzz_process.extractOne(val_rare, candidats, scorer=fuzz.ratio)
            if score >= FUZZY_SEUIL and val_rare != meilleur:
                corrections_col[val_rare] = meilleur
        if corrections_col:
            avant = df[col].copy()
            df[col] = df[col].replace(corrections_col)
            nb = int((avant != df[col]).sum())
            if nb > 0:
                ok(f"Fuzzy [{col}] : {nb} cellule(s)")
                total_corrections += nb
    if total_corrections == 0:
        ok("Fuzzy clustering : aucune typo détectée")
    return df


def corriger_acronymes(df: pd.DataFrame, formes_originales: set, label: str = "") -> pd.DataFrame:
    titre(f"ÉTAPE 7 - Acronymes stricts [{label}]")
    acronymes_originaux = {
        f for f in formes_originales
        if isinstance(f, str) and f.isupper() and 1 < len(f) <= MAX_ACRONYME
        and f.isalpha() and ' ' not in f
    }
    total = 0
    for col in df.select_dtypes(include="object").columns:
        vals = df[col].dropna().unique().tolist()
        if len(vals) > 100:
            continue
        corrections_col = {}
        for val in vals:
            if not isinstance(val, str) or val == VALEUR_VIDE:
                continue
            v_upper = val.upper()
            if v_upper in acronymes_originaux and val != v_upper and val.isalpha() and ' ' not in val:
                corrections_col[val] = v_upper
        if corrections_col:
            avant = df[col].copy()
            df[col] = df[col].replace(corrections_col)
            nb = int((avant != df[col]).sum())
            if nb > 0:
                ok(f"Acronymes [{col}] : {nb} cellule(s)")
                total += nb
    if total == 0:
        ok("Acronymes : aucune correction")
    return df


def corriger_negatifs(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    titre(f"ÉTAPE 8 - Valeurs négatives [{label}]")
    total = 0
    for col in df.select_dtypes(include=[np.number]).columns:
        n = int((df[col] < 0).sum())
        if n > 0:
            df[col] = np.clip(df[col], 0, None)
            ok(f"{col:<40}: {n} valeur(s) bornée(s) à 0")
            total += n
    if total == 0:
        ok("Aucune valeur négative détectée")
    return df


def verifier_manquants_finaux(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    """
    v17 - Traitement final des valeurs manquantes.
    
    Pour les numériques : utilise la MÉDIANE (pas 0) afin d'éviter
    les "0" parasites dans le dashboard.
    Pour les textes : utilise le MODE ou VALEUR_VIDE.
    """
    titre(f"ÉTAPE 9 - Valeurs manquantes restantes [{label}]")
    manquants = df.isnull().sum()
    total = manquants.sum()
    if total == 0:
        ok("Aucune valeur manquante ✓")
    else:
        for col, nb in manquants[manquants > 0].items():
            if pd.api.types.is_numeric_dtype(df[col]):
                v_non_nul = df[col].dropna()
                if len(v_non_nul) > 0:
                    med = float(v_non_nul.median())
                    df[col] = df[col].fillna(med)
                    ok(f"{col:<40}: {nb} vide(s) → médiane ({med:.2f})")
                else:
                    # Colonne entièrement vide → mettre 0 en dernier recours
                    df[col] = df[col].fillna(0)
                    ok(f"{col:<40}: {nb} vide(s) → 0 (colonne entièrement vide)")
            else:
                mode_vals = df[col].mode()
                if len(mode_vals) > 0 and mode_vals[0] != VALEUR_VIDE:
                    v = mode_vals[0]
                else:
                    v = VALEUR_VIDE
                df[col] = df[col].fillna(v)
                ok(f"{col:<40}: {nb} vide(s) → mode ('{v}')")
    return df


def enrichir(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    titre(f"ÉTAPE 10 - Enrichissement automatique [{label}]")
    n = 0
    for col in df.columns:
        if "date" in col.lower():
            try:
                serie_date = pd.to_datetime(df[col], errors="coerce")
                if serie_date.notna().sum() > 0:
                    col_annee = f"annee_{col}" if col != "date" else "annee"
                    col_mois  = f"mois_{col}"  if col != "date" else "mois"
                    if col_annee not in df.columns:
                        df[col_annee] = serie_date.dt.year.fillna(0).astype(int)
                        ok(f"'{col_annee}' extraite depuis '{col}'")
                        n += 1
                    if col_mois not in df.columns:
                        df[col_mois] = serie_date.dt.month.fillna(0).astype(int)
                        ok(f"'{col_mois}' extraite depuis '{col}'")
                        n += 1
            except Exception:
                pass

    mots_montant = ["revenu", "montant", "valeur", "ca", "vente", "export", "total", "salaire"]
    for col in df.select_dtypes(include=[np.number]).columns:
        if (df[col].max() > 10000
                and "k" not in col.lower()
                and "id" not in col.lower()
                and "annee" not in col.lower()
                and "mois" not in col.lower()
                and any(m in col.lower() for m in mots_montant)):
            col_k = col.rstrip('_') + "_k"
            if col_k not in df.columns:
                df[col_k] = (df[col] / 1000).round(3)
                ok(f"'{col_k}' créée (÷ 1000)")
                n += 1

    if n == 0:
        info("Aucun enrichissement applicable")
    return df


# ════════════════════════════════════════════════════════════════
# SCHÉMA RELATIONNEL
# ════════════════════════════════════════════════════════════════
def _sans_accent(s: str) -> str:
    return ''.join(
        c for c in unicodedata.normalize('NFD', s)
        if unicodedata.category(c) != 'Mn'
    )


def detecter_schema(dfs: dict) -> dict:
    schema = {"liaisons": [], "table_fait": None, "dims": []}
    if len(dfs) < 2:
        return schema

    pks = {}
    for nom, df in dfs.items():
        id_cols = [c for c in df.columns if c.lower().startswith("id_")]
        if not id_cols:
            continue
        nom_lower = _sans_accent(nom.lower().rstrip("s"))
        pk = min(id_cols, key=lambda c: (0 if nom_lower in _sans_accent(c.lower()) else 1, len(c)))
        pks[nom] = (pk, set(df[pk].dropna().tolist()), _sans_accent(pk.lower()))

    liaisons = []
    scores_fk = {nom: 0 for nom in dfs}
    for nom_src, df_src in dfs.items():
        id_cols_src = [c for c in df_src.columns if c.lower().startswith("id_")]
        for col_fk in id_cols_src:
            valeurs_fk  = set(df_src[col_fk].dropna().tolist())
            col_fk_norm = _sans_accent(col_fk.lower())
            for nom_cible, (col_pk, valeurs_pk, col_pk_norm) in pks.items():
                if nom_cible == nom_src:
                    continue
                if col_fk_norm == col_pk_norm and len(valeurs_fk & valeurs_pk) > 0:
                    lien = {
                        "source_table": nom_src, "source_col": col_fk,
                        "cible_table":  nom_cible, "cible_col": col_pk
                    }
                    if lien not in liaisons:
                        liaisons.append(lien)
                        scores_fk[nom_src] += 1
                    break

    schema["liaisons"] = liaisons

    if scores_fk:
        table_fait = max(scores_fk, key=scores_fk.get)
        if scores_fk[table_fait] >= 1:
            schema["table_fait"] = table_fait
            schema["dims"] = [n for n in dfs if n != table_fait]

    return schema


def afficher_schema(schema: dict, nom_fichier: str) -> None:
    if not schema["liaisons"]:
        return
    sous_titre(f"SCHÉMA RELATIONNEL DÉTECTÉ - {nom_fichier}")
    if schema["table_fait"]:
        nb_fk = len([l for l in schema["liaisons"] if l["source_table"] == schema.get("table_fait")])
        ok(f"Table de FAIT  : {schema['table_fait']}  ({nb_fk} FK détectée(s))")
        ok(f"Tables Dimension : {schema['dims']}")
    print()
    for l in schema["liaisons"]:
        typ = "FAIT → dim" if l["source_table"] == schema.get("table_fait") else "dim  → dim"
        info(f"  [{typ}]  {l['source_table']}.{l['source_col']}  →  {l['cible_table']}.{l['cible_col']}")


def sauvegarder_schema(schema: dict, nom_fichier: str, chemin_exports: Path) -> None:
    if not schema["liaisons"]:
        return
    nom_schema = f"{Path(nom_fichier).stem}_schema.txt"
    chemin = chemin_exports / nom_schema
    lignes = [
        f"SCHÉMA RELATIONNEL - {nom_fichier}",
        "=" * 60,
        f"Table de fait    : {schema.get('table_fait', 'N/A')}",
        f"Tables dimension : {schema.get('dims', [])}",
        "",
        "Liaisons FK → PK :",
        "-" * 40,
    ]
    for l in schema["liaisons"]:
        typ = "FAIT" if l["source_table"] == schema.get("table_fait") else "dim "
        lignes.append(f"  [{typ} → dim]  {l['source_table']}.{l['source_col']}  →  {l['cible_table']}.{l['cible_col']}")

    chemin.write_text("\n".join(lignes), encoding="utf-8")
    ok(f"Schéma relationnel → {chemin}")


# ════════════════════════════════════════════════════════════════
# ★ ÉTAPE 11 - CRÉATION DE LA TABLE JOINTE
# ════════════════════════════════════════════════════════════════
def creer_table_jointe(
    dfs_propres: dict,
    schema: dict,
    stem_source: str,
    chemin_mapping: Path,
    chemin_exports: Path
) -> Path | None:
    """Crée la table jointe (DATASET PRINCIPAL) depuis la table de fait + dimensions."""

    nom_fait = schema.get("table_fait")
    liaisons  = schema.get("liaisons", [])

    if not nom_fait or not liaisons:
        info("Pas de table de fait ou de liaisons → pas de table jointe")
        return None

    if nom_fait not in dfs_propres:
        warn(f"Table de fait '{nom_fait}' non trouvée dans les DataFrames nettoyés")
        return None

    titre("ÉTAPE 11 - Création de la TABLE JOINTE (dataset principal)")
    info(f"Table de fait    : {nom_fait}")
    info(f"Dimensions à joindre : {[l['cible_table'] for l in liaisons if l['source_table'] == nom_fait]}")

    df_joint = dfs_propres[nom_fait].copy()
    fk_a_supprimer = []

    for lien in liaisons:
        if lien["source_table"] != nom_fait:
            continue

        nom_dim   = lien["cible_table"]
        col_fk    = lien["source_col"]
        col_pk    = lien["cible_col"]

        if nom_dim not in dfs_propres:
            warn(f"  Dimension '{nom_dim}' introuvable → sautée")
            continue

        df_dim = dfs_propres[nom_dim].copy()

        if col_fk not in df_joint.columns:
            warn(f"  FK '{col_fk}' absente de la table de fait → sautée")
            continue
        if col_pk not in df_dim.columns:
            warn(f"  PK '{col_pk}' absente de '{nom_dim}' → sautée")
            continue

        cols_avant = set(df_joint.columns)
        cols_dim = set(df_dim.columns)
        cols_fait_existantes = set(df_joint.columns) - {col_fk}
        conflits = (cols_dim - {col_pk}) & cols_fait_existantes

        if conflits:
            info(f"  Conflits de noms détectés : {conflits} → suffixes _fait / _dim")
            df_joint = df_joint.rename(columns={c: f"{c}_fait" for c in conflits})
            df_dim   = df_dim.rename(columns={c: f"{c}_dim"   for c in conflits if c in df_dim.columns})

        df_joint = df_joint.merge(
            df_dim,
            left_on=col_fk,
            right_on=col_pk,
            how="left",
            suffixes=("", "_dim_extra")
        )

        cols_extra = [c for c in df_joint.columns if c.endswith("_dim_extra")]
        if cols_extra:
            df_joint = df_joint.drop(columns=cols_extra)

        fk_a_supprimer.append(col_fk)

        cols_apres = set(df_joint.columns)
        nouvelles = cols_apres - cols_avant
        ok(f"  JOIN {nom_fait}.{col_fk} → {nom_dim}.{col_pk} : +{len(nouvelles)} colonnes")
        info(f"    Nouvelles colonnes : {sorted(list(nouvelles))[:8]}")

    fk_reelles_a_supprimer = [c for c in fk_a_supprimer if c in df_joint.columns]
    if fk_reelles_a_supprimer:
        df_joint = df_joint.drop(columns=fk_reelles_a_supprimer)
        ok(f"  FKs supprimées : {fk_reelles_a_supprimer}")

    cols_pk_dims   = [lien["cible_col"] for lien in liaisons
                      if lien["source_table"] == nom_fait and lien["cible_col"] in df_joint.columns]
    cols_ids_fait  = [c for c in df_joint.columns if re.match(r'id_', c.lower()) and c not in cols_pk_dims]
    cols_metier    = [c for c in df_joint.columns if c not in cols_pk_dims and c not in cols_ids_fait]

    ordre_final = cols_pk_dims + cols_metier + cols_ids_fait
    df_joint = df_joint[[c for c in ordre_final if c in df_joint.columns]]

    nom_jointe = f"{stem_source}_JOINTE.csv"
    chemin_jointe = chemin_mapping / nom_jointe
    df_joint.to_csv(str(chemin_jointe), index=False, encoding="utf-8-sig")

    ok(f"TABLE JOINTE → {chemin_jointe}")
    info(f"  Dimensions   : {df_joint.shape[0]} lignes × {df_joint.shape[1]} colonnes")
    info(f"  Table de fait source : {len(dfs_propres[nom_fait])} lignes")
    info(f"  Colonnes finales : {df_joint.columns.tolist()[:10]}{'…' if len(df_joint.columns) > 10 else ''}")

    _generer_rapport_jointure(df_joint, schema, stem_source, chemin_jointe, chemin_exports)

    return chemin_jointe


def _generer_rapport_jointure(
    df_joint: pd.DataFrame,
    schema: dict,
    stem_source: str,
    chemin_jointe: Path,
    chemin_exports: Path
) -> None:
    nom_rapport = f"{stem_source}_JOINTE_rapport.txt"
    chemin_rapport = chemin_exports / nom_rapport

    liaisons = schema.get("liaisons", [])
    dims_jointes = [l["cible_table"] for l in liaisons if l["source_table"] == schema.get("table_fait")]

    lignes = [
        f"RAPPORT DE LA TABLE JOINTE - {stem_source}",
        "=" * 60,
        f"Fichier         : {chemin_jointe}",
        f"Table de fait   : {schema.get('table_fait', 'N/A')}",
        f"Dimensions jointes : {dims_jointes}",
        "",
        f"Dimensions du résultat :",
        f"  Lignes   : {df_joint.shape[0]}",
        f"  Colonnes : {df_joint.shape[1]}",
        "",
        "Colonnes disponibles :",
        "-" * 40,
    ]

    for col in df_joint.columns:
        dtype = str(df_joint[col].dtype)
        n_u   = df_joint[col].nunique()
        n_vide = int((df_joint[col] == "N/D").sum()) if df_joint[col].dtype == object else 0
        lignes.append(f"  {col:<45} {dtype:<12} ({n_u} valeurs uniques)"
                      + (f"  ({n_vide} N/D)" if n_vide > 0 else ""))

    lignes += [
        "",
        "Aperçu (5 premières lignes) :",
        "-" * 40,
        df_joint.head(5).to_string(index=False),
        "",
        "=" * 60,
        "UTILISATION DANS LE PIPELINE :",
        "  - Ce fichier est le DATASET PRINCIPAL pour l'API et le dashboard",
        "  - Il contient déjà tous les libellés des dimensions",
        "  - Les colonnes ID techniques (FK) ont été supprimées",
        "  - Les colonnes ID de référence (PK des dims) sont conservées",
        f"  - URL API : http://localhost:8006/kpi?dataset={stem_source}_JOINTE",
    ]

    chemin_rapport.write_text("\n".join(lignes), encoding="utf-8")
    ok(f"Rapport jointure → {chemin_rapport}")


# ════════════════════════════════════════════════════════════════
# RAPPORT DE NETTOYAGE
# ════════════════════════════════════════════════════════════════
def generer_rapport(
    df_avant: pd.DataFrame,
    df_apres: pd.DataFrame,
    source: Path,
    destination: Path,
    stats_corrections: dict,
    nom_feuille: str = ""
) -> str:
    lignes_avant = stats_corrections.get("lignes_avant", len(df_avant))
    lignes_apres = len(df_apres)
    supprimees   = lignes_avant - lignes_apres
    pct_supp     = (supprimees / lignes_avant * 100) if lignes_avant > 0 else 0

    nd_count = sum(
        (df_apres[c] == VALEUR_VIDE).sum()
        for c in df_apres.select_dtypes(include="object").columns
    )

    try:
        stats = df_apres.describe(include="all").round(2)
        stats_txt = f"\nStatistiques finales :\n{stats.to_string()}\n"
    except Exception:
        stats_txt = ""

    apercu_txt = f"\nAperçu (10 premières lignes) :\n{df_apres.head(10).to_string(index=False)}\n"

    return f"""RAPPORT DE NETTOYAGE - Section 1  (v17)
{'=' * 60}

Source            : {source}
Destination       : {destination}
Feuille           : {nom_feuille if nom_feuille else 'N/A'}
Version           : v17 (fix valeur vide 0 → médiane)
Seuil fuzzy       : {FUZZY_SEUIL}%

Lignes initiales  : {lignes_avant}
Lignes finales    : {lignes_apres}
Lignes supprimées : {supprimees} ({pct_supp:.1f}%)
Colonnes finales  : {len(df_apres.columns)}
Valeurs 'N/D'    : {nd_count}

{stats_txt}{apercu_txt}
"""


# ════════════════════════════════════════════════════════════════
# NETTOYAGE D'UN DATAFRAME (pipeline complet)
# ════════════════════════════════════════════════════════════════
def nettoyer_df(
    df: pd.DataFrame,
    nom_feuille: str,
    source: Path,
    chemin_sortie: Path,
    chemin_exports: Path,
    nom_csv_sortie: str
) -> pd.DataFrame:
    df_avant     = df.copy()
    lignes_avant = len(df)

    formes_originales = set()
    for col in df.select_dtypes(include="object").columns:
        for v in df[col].dropna().unique():
            formes_originales.add(str(v))

    stats = {"lignes_avant": lignes_avant}

    diagnostiquer(df, label=nom_feuille)
    stats["doublons_detectes"] = int(df.duplicated().sum())

    df = supprimer_doublons(df, label=nom_feuille)
    stats["doublons_supprimes"] = lignes_avant - len(df)

    df = gerer_valeurs_manquantes(df, label=nom_feuille)
    df = normaliser_strip(df, label=nom_feuille)
    df = forme_dominante(df, label=nom_feuille)
    df = clustering_fuzzy(df, label=nom_feuille)
    df = corriger_acronymes(df, formes_originales=formes_originales, label=nom_feuille)
    df = corriger_negatifs(df, label=nom_feuille)
    df = verifier_manquants_finaux(df, label=nom_feuille)
    df = enrichir(df, label=nom_feuille)

    titre(f"SAUVEGARDE - {nom_feuille}")
    chemin_csv = chemin_sortie / nom_csv_sortie
    df.to_csv(str(chemin_csv), index=False, encoding="utf-8-sig")
    ok(f"CSV sauvegardé → {chemin_csv}")
    info(f"{lignes_avant} → {len(df)} lignes - {len(df.columns)} colonnes")

    nom_rapport    = Path(nom_csv_sortie).stem + "_rapport_nettoyage.txt"
    chemin_rapport = chemin_exports / nom_rapport
    rapport = generer_rapport(df_avant, df, source, chemin_csv, stats, nom_feuille)
    chemin_rapport.write_text(rapport, encoding="utf-8")
    ok(f"Rapport → {chemin_rapport}")

    return df


# ════════════════════════════════════════════════════════════════
# TRAITEMENT D'UN FICHIER COMPLET (v16)
# ════════════════════════════════════════════════════════════════
def traiter_fichier(
    chemin_source: Path,
    chemin_sortie_base: Path,
    chemin_exports_base: Path
) -> list:
    titre(f"ÉTAPE 0 - Chargement  [{chemin_source.name}]")

    dfs_bruts = charger_fichier(chemin_source)
    mono      = len(dfs_bruts) == 1
    stem      = _stem_propre(chemin_source)

    if mono:
        chemin_core, chemin_mapping, chemin_exports = creer_dossiers_fichier_v16(
            chemin_source, chemin_sortie_base, chemin_exports_base, multi_feuilles=False
        )
    else:
        chemin_core, chemin_mapping, chemin_exports = creer_dossiers_fichier_v16(
            chemin_source, chemin_sortie_base, chemin_exports_base, multi_feuilles=True
        )

    schema = {}
    if not mono:
        schema = detecter_schema(dfs_bruts)
        afficher_schema(schema, chemin_source.name)
        sauvegarder_schema(schema, chemin_source.name, chemin_exports)

    resultats   = []
    dfs_propres = {}

    for nom_feuille, df_brut in dfs_bruts.items():
        sous_titre(f"FEUILLE : {nom_feuille}  ({len(df_brut)} lignes × {len(df_brut.columns)} colonnes)")

        nom_csv = nom_csv_pour_feuille(chemin_source, nom_feuille, mono)

        df_propre = nettoyer_df(
            df=df_brut.copy(),
            nom_feuille=nom_feuille,
            source=chemin_source,
            chemin_sortie=chemin_core,
            chemin_exports=chemin_exports,
            nom_csv_sortie=nom_csv
        )

        dfs_propres[nom_feuille] = df_propre
        typ = "★" if nom_feuille == schema.get("table_fait") else " "
        resultats.append({
            "feuille":    nom_feuille,
            "avant":      len(df_brut),
            "apres":      len(df_propre),
            "supprimees": len(df_brut) - len(df_propre),
            "csv":        nom_csv,
            "chemin_csv": chemin_core / nom_csv,
            "type":       typ
        })

    chemin_jointe = None
    if not mono and schema.get("table_fait") and schema.get("liaisons") and chemin_mapping:
        chemin_jointe = creer_table_jointe(
            dfs_propres=dfs_propres,
            schema=schema,
            stem_source=stem,
            chemin_mapping=chemin_mapping,
            chemin_exports=chemin_exports
        )

        if chemin_jointe:
            print(f"\n  {VERT}{GRAS}{'─' * 60}{RESET}")
            print(f"  {VERT}{GRAS}  ★ TABLE JOINTE CRÉÉE : {chemin_jointe.name}{RESET}")
            print(f"  {VERT}{GRAS}    → Dataset principal pour l'API et le dashboard{RESET}")
            print(f"  {VERT}{GRAS}    → URL : /kpi?dataset={stem}_JOINTE{RESET}")
            print(f"  {VERT}{GRAS}{'─' * 60}{RESET}\n")

    if not mono:
        titre("RÉSUMÉ GLOBAL - FEUILLES TRAITÉES")
        print(f"\n  {GRAS}{'Feuille':<25} {'Avant':>6}  {'Après':>6}  {'Supp.':>6}  Fichier CSV{RESET}")
        print(f"  {'─' * 25}  {'─' * 6}  {'─' * 6}  {'─' * 6}  {'─' * 44}")
        for r in resultats:
            etoile = f" {JAUNE}★ fait{RESET}" if r['type'] == '★' else ''
            print(f"  {VERT}{r['feuille']:<25}{RESET} {r['avant']:>6}  {r['apres']:>6}  {r['supprimees']:>6}  {r['csv']}{etoile}")

        if chemin_jointe:
            print(f"\n  {VERT}{'─' * 80}{RESET}")
            print(f"  {VERT}{GRAS}  TABLE JOINTE (dataset principal) : {chemin_jointe.name}{RESET}")

    for r in resultats:
        r["dossier_data"]    = chemin_core
        r["dossier_exports"] = chemin_exports
        r["dossier_mapping"] = chemin_mapping

    if chemin_jointe:
        resultats.append({
            "feuille":       "_JOINTE",
            "avant":         sum(r["avant"] for r in resultats if r["feuille"] != "_JOINTE"),
            "apres":         len(pd.read_csv(str(chemin_jointe))),
            "supprimees":    0,
            "csv":           chemin_jointe.name,
            "chemin_csv":    chemin_jointe,
            "type":          "JOINTE",
            "dossier_data":  chemin_mapping,
            "dossier_exports": chemin_exports,
            "dossier_mapping": chemin_mapping,
            "est_jointe":    True
        })

    return resultats


# ════════════════════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════════════════════
def main():
    env = charger_env()

    racine         = Path(__file__).resolve().parent.parent
    chemin_sortie  = racine / "data_structure"
    chemin_exports = racine / "exports"

    chemin_sortie.mkdir(parents=True, exist_ok=True)
    chemin_exports.mkdir(parents=True, exist_ok=True)

    dossiers_source = construire_dossiers_source(env)

    print(f"\n{BLEU}{GRAS}{'=' * 60}{RESET}")
    print(f"{BLEU}{GRAS}  NETTOYAGE - Section 1  (v17 - fix valeur vide 0){RESET}")
    print(f"{BLEU}{GRAS}  100% Pandas+NumPy - SDK Generative AI : NON utilisé{RESET}")
    print(f"{BLEU}{GRAS}{'=' * 60}{RESET}")

    info(f"Racine projet  : {racine}")
    info(f"Structure de sortie :")
    info(f"  data_structure/<fichier>/")
    info(f"    core_data/       ← tables nettoyées individuelles")
    info(f"    mapping_tables/  ← <fichier>_JOINTE.csv (dataset principal)")
    info(f"  exports/<fichier>/ ← rapports + schéma")
    info(f"\nValeur vide    : '{VALEUR_VIDE}'")

    if FUZZY_OK:
        ok(f"thefuzz        : ✓ disponible")
    else:
        warn(f"thefuzz        : ✗ non installé (pip install thefuzz)")

    fichiers_env = env.get("DIRTY_FILE", "")
    noms_fichiers = [f.strip() for f in fichiers_env.split(",") if f.strip()] if fichiers_env else []

    if noms_fichiers:
        info(f"Fichiers dans DIRTY_FILE (.env) : {noms_fichiers}")

    try:
        saisie = input(f"\n  Fichiers source (virgule pour plusieurs) : ").strip()
    except EOFError:
        saisie = ""

    if saisie:
        noms_fichiers = [f.strip() for f in saisie.split(",") if f.strip()]

    if not noms_fichiers:
        err("Aucun fichier spécifié. Arrêt.")
        sys.exit(1)

    chemins_sources = []
    for nom in noms_fichiers:
        chemin = resoudre_chemin_source(nom, dossiers_source)
        if chemin is None:
            err(f"Fichier introuvable : {nom}")
            sys.exit(1)
        chemins_sources.append(chemin)

    print(f"\n{BLEU}{GRAS}{'=' * 60}{RESET}")
    print(f"{BLEU}{GRAS}  TRAITEMENT DE {len(chemins_sources)} FICHIER(S){RESET}")
    print(f"{BLEU}{GRAS}{'=' * 60}{RESET}\n")

    tous_resultats = []
    for i, chemin in enumerate(chemins_sources, 1):
        sous_titre(f"FICHIER {i}/{len(chemins_sources)} - {chemin.name}")
        resultats = traiter_fichier(chemin, chemin_sortie, chemin_exports)
        tous_resultats.append((chemin.name, resultats))

    print(f"\n{VERT}{GRAS}{'=' * 60}{RESET}")
    print(f"{VERT}{GRAS}  ✓ SECTION 1 TERMINÉE{RESET}")
    print(f"{VERT}{GRAS}{'=' * 60}{RESET}")

    for nom_f, resultats in tous_resultats:
        stem = _stem_propre(Path(nom_f))
        jointe = next((r for r in resultats if r.get("est_jointe")), None)

        ok(f"{nom_f}")

        if jointe:
            print(f"\n    {JAUNE}{GRAS}★ DATASET PRINCIPAL (table jointe) :{RESET}")
            print(f"       {VERT}{jointe['chemin_csv']}{RESET}")
            print(f"       {jointe['apres']} lignes · prêt pour API/Dashboard")
            print(f"\n    {BLEU}Tables individuelles (core_data) :{RESET}")
        else:
            print(f"\n    {BLEU}Données nettoyées :{RESET}")

        for r in resultats:
            if not r.get("est_jointe"):
                etoile = f" {JAUNE}★{RESET}" if r['type'] == '★' else ''
                info(f"  {r['csv']}  ({r['avant']} → {r['apres']} lignes){etoile}")

        print(f"\n    {BLEU}Prochaine étape :{RESET}")
        if jointe:
            info(f"  uvicorn api.main:app --reload --port 8006")
            info(f"  GET /kpi?dataset={stem}_JOINTE   ← dataset principal")
        else:
            info(f"  uvicorn api.main:app --reload --port 8006")
            info(f"  GET /kpi?dataset={stem}")
        print()


if __name__ == "__main__":
    main()