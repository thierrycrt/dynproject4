"""Outils de normalisation et de validation des valeurs texte."""
from __future__ import annotations

import re
import unicodedata

import pandas as pd

# Format attendu pour chaque type de colonne (après correction).
FORMATS = {
    "code": re.compile(r"[A-Z0-9][A-Z0-9_\-]*"),
    "entier": re.compile(r"-?\d+"),
    "decimal": re.compile(r"-?\d+(,\d+)?"),
    "date": re.compile(r"\d{4}-\d{2}-\d{2}"),
    "heure": re.compile(r"([01]\d|2[0-3]):[0-5]\d"),
    "booleen": re.compile(r"True|False"),
    "ean": re.compile(r"\d{13}"),
}
# Un nombre écrit avec un point décimal : 12.5
NOMBRE_AVEC_POINT = re.compile(r"-?\d+\.\d+")


def sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(caractere for caractere in decompose if unicodedata.category(caractere) != "Mn")


def cle_de_comparaison(texte: str) -> str:
    """Forme simplifiée pour comparer deux textes : minuscules, sans accents, espaces uniques."""
    return " ".join(sans_accents(texte).lower().split())


def ecriture_de_reference(valeurs: pd.Series) -> dict[str, str]:
    """Pour chaque forme simplifiée, l'écriture la plus fréquente.

    Exemple : « Soins visage » (900 fois) et « SOINS VISAGE » (2 fois) -> « Soins visage ».
    """
    comptes = valeurs.value_counts()
    reference: dict[str, str] = {}
    for ecriture in comptes.index:             # du plus fréquent au moins fréquent
        reference.setdefault(cle_de_comparaison(ecriture), ecriture)
    return reference


def est_au_format(valeurs: pd.Series, type_colonne: str) -> pd.Series:
    """True si la valeur respecte le format du type. Le texte libre est toujours valide."""
    if type_colonne == "texte":
        return pd.Series(True, index=valeurs.index)
    valide = valeurs.str.fullmatch(FORMATS[type_colonne])
    if type_colonne == "date":
        # Le format ne suffit pas : 2025-02-30 n'existe pas.
        valide &= pd.to_datetime(valeurs, format="%Y-%m-%d", errors="coerce").notna()
    return valide


def ean13_valide(code: str) -> bool:
    """Vérifie la clé de contrôle d'un code EAN-13."""
    if not FORMATS["ean"].fullmatch(code):
        return False
    somme = sum(int(chiffre) * (3 if position % 2 else 1) for position, chiffre in enumerate(code[:12]))
    return (10 - somme % 10) % 10 == int(code[12])


def en_nombre(valeurs: pd.Series) -> pd.Series:
    """Texte « 12,5 » -> nombre 12.5 (NaN si impossible)."""
    return pd.to_numeric(valeurs.str.replace(",", ".", regex=False), errors="coerce")
