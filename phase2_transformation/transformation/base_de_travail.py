"""Ouverture des bases DuckDB de la phase 2 : mémoire limitée, dossiers limités, réglages verrouillés.

Si la mémoire ne suffit pas, DuckDB écrit le surplus dans un dossier temporaire de la sortie, effacé à la fin.
"""
from __future__ import annotations

from pathlib import Path

import duckdb

# DuckDB prend 80 % de la mémoire par défaut. On en garde 5/8, soit la moitié de la mémoire de
# l'ordinateur : le reste est laissé aux autres programmes (même règle que la phase 1).
PART_DE_LA_LIMITE_DUCKDB = 5 / 8


def texte_sql(valeur) -> str:
    """Écrit un texte Python comme un texte SQL, apostrophes protégées."""
    return "'" + str(valeur).replace("'", "''") + "'"


def chemin_sql(chemin: Path) -> str:
    """Écrit un chemin comme un texte SQL, avec des « / » (accepté aussi sous Windows)."""
    return texte_sql(Path(chemin).as_posix())


def limite_memoire(connexion: duckdb.DuckDBPyConnection, memoire_max_go: int | None) -> str:
    """La limite demandée, ou la moitié de la mémoire de l'ordinateur."""
    if memoire_max_go is not None:
        return f"{int(memoire_max_go)}GB"
    # DuckDB écrit sa limite sous la forme « 12.5 GiB ».
    quantite, unite = connexion.execute("SELECT current_setting('memory_limit')").fetchall()[0][0].split()
    return f"{float(quantite) * PART_DE_LA_LIMITE_DUCKDB:.1f}{unite}"


def ouvrir_base(fichier_base: Path, dossier_temporaire: Path, memoire_max_go: int | None = None,
                lecture_seule: bool = False) -> duckdb.DuckDBPyConnection:
    """Ouvre une base de travail et limite sa mémoire."""
    connexion = duckdb.connect(str(fichier_base), read_only=lecture_seule)
    connexion.execute(f"SET memory_limit = {texte_sql(limite_memoire(connexion, memoire_max_go))}")
    connexion.execute(f"SET temp_directory = {chemin_sql(dossier_temporaire)}")
    # L'ordre des lignes n'a pas de sens dans ces tables : ne pas le garder économise de la mémoire.
    connexion.execute("SET preserve_insertion_order = false")
    return connexion


def verrouiller(connexion: duckdb.DuckDBPyConnection, dossier_autorise: Path | None = None) -> None:
    """Interdit l'accès aux fichiers, sauf dans dossier_autorise, puis verrouille les réglages."""
    if dossier_autorise is not None:
        connexion.execute(f"SET allowed_directories = [{chemin_sql(dossier_autorise)}]")
    connexion.execute("SET enable_external_access = false")
    connexion.execute("SET lock_configuration = true")
