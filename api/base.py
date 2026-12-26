"""Accès à la base DuckDB de la phase 3, en lecture seule.

La base est ouverte au début de chaque requête et refermée à la fin.
Ainsi, la phase 3 peut la remplacer à tout moment, même sous Windows (où un fichier ouvert est verrouillé).
"""
from __future__ import annotations

from collections.abc import Iterator

import duckdb
import polars as pl
from fastapi import HTTPException, Request, status


def connexion_lecture(requete: Request) -> Iterator[duckdb.DuckDBPyConnection]:
    """Dépendance FastAPI : une connexion en lecture seule, fermée après la réponse."""
    chemin = requete.app.state.reglages.chemin_base
    if requete.app.state.executions.base_en_remplacement.is_set():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Base en cours de rechargement, réessaie.",
                            headers={"Retry-After": "10"})
    if not chemin.is_file():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Base absente : lance d'abord la phase 3 (chargement).")
    try:
        connexion = duckdb.connect(str(chemin), read_only=True)
    except duckdb.Error:
        # Par exemple pendant que la phase 3 remplace la base.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Base indisponible, réessaie dans un instant.")
    try:
        yield connexion
    finally:
        connexion.close()


def en_dictionnaires(tableau: pl.DataFrame) -> list[dict]:
    """Lignes d'un tableau -> liste de dictionnaires, avec None à la place des valeurs manquantes."""
    return tableau.to_dicts()
