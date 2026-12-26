"""Outils communs autour des tableaux Polars : lire une requête, préparer du JSON, écrire un CSV pour Excel, afficher.

Utilisé par le tableau de bord, les pages HTML et l'API : une seule version de ce code.
"""
from __future__ import annotations

import duckdb
import polars as pl
import polars.selectors as colonnes_de_type


def lire(connexion: duckdb.DuckDBPyConnection, texte_sql: str, parametres: list | None = None) -> pl.DataFrame:
    """Résultat d'une requête. Les valeurs passent en paramètres (?), jamais collées dans le texte SQL.

    DuckDB rend les sommes et les montants en type « Decimal » : on les convertit en nombres à virgule ordinaires.
    """
    tableau = connexion.sql(texte_sql, params=parametres or []).pl()
    return tableau.with_columns(colonnes_de_type.decimal().cast(pl.Float64))


def tableau_de_lignes(lignes: list[dict]) -> pl.DataFrame:
    """Une liste de dictionnaires -> un tableau. Toutes les lignes servent à deviner le type des colonnes."""
    return pl.DataFrame(lignes, infer_schema_length=None)


def csv_pour_excel(tableau: pl.DataFrame) -> bytes:
    """Format français pour Excel : séparateur « ; », virgule décimale, UTF-8 avec BOM (accents bien affichés)."""
    return tableau.write_csv(separator=";", decimal_comma=True).encode("utf-8-sig")


def afficher_en_entier(tableau: pl.DataFrame) -> None:
    """Affiche toutes les lignes et toutes les colonnes dans le terminal."""
    with pl.Config(tbl_formatting="ASCII_MARKDOWN", tbl_rows=-1, tbl_cols=-1, tbl_width_chars=1000,
                   fmt_str_lengths=200, tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True):
        print(tableau)
