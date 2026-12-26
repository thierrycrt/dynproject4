"""Lecture d'une requête DuckDB dans un tableau Polars, avec des types simples."""
from __future__ import annotations

import polars as pl
import polars.selectors as colonnes_de_type


def lire_tableau(connexion, texte_sql: str, parametres: dict | None = None) -> pl.DataFrame:
    """Résultat d'une requête. Les valeurs passent en paramètres, jamais collées dans le texte SQL.

    DuckDB rend les sommes et les montants en type « Decimal » : on les convertit en nombres à virgule ordinaires.
    """
    tableau = connexion.sql(texte_sql, params=parametres or {}).pl()
    return tableau.with_columns(colonnes_de_type.decimal().cast(pl.Float64))
