"""Base DuckDB de travail : réglages, sécurité et petits outils pour écrire le SQL.

La base est en mémoire. Si la mémoire ne suffit pas, DuckDB écrit le surplus dans un dossier
temporaire de la sortie, effacé à la fin.

Sécurité : DuckDB ne peut lire et écrire que dans le dossier source et le dossier de sortie.
Ce réglage est ensuite verrouillé.
"""
from __future__ import annotations

from pathlib import Path

import duckdb

FICHIER_OUTILS_SQL = Path(__file__).resolve().parent / "sql" / "outils_controle.sql"
# DuckDB prend 80 % de la mémoire par défaut. On en garde 5/8, soit la moitié de la mémoire de
# l'ordinateur : le reste est laissé aux autres programmes.
PART_DE_LA_LIMITE_DUCKDB = 5 / 8


def texte_sql(valeur: str) -> str:
    """Écrit un texte Python comme un texte SQL, apostrophes protégées."""
    return "'" + str(valeur).replace("'", "''") + "'"


def nom_sql(nom: str) -> str:
    """Écrit un nom de colonne entre guillemets, pour les noms lus dans un fichier."""
    return '"' + str(nom).replace('"', '""') + '"'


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


def ouvrir_base_de_travail(dossier_source: Path, dossier_sortie: Path, dossier_temporaire: Path,
                           memoire_max_go: int | None = None) -> duckdb.DuckDBPyConnection:
    """Ouvre la base, limite sa mémoire et ses dossiers, puis crée les outils SQL et les tables de suivi."""
    connexion = duckdb.connect()
    connexion.execute(f"SET memory_limit = {texte_sql(limite_memoire(connexion, memoire_max_go))}")
    connexion.execute(f"SET temp_directory = {chemin_sql(dossier_temporaire)}")
    # Les lignes gardent l'ordre du fichier : le numéro de ligne en dépend.
    connexion.execute("SET preserve_insertion_order = true")
    connexion.execute(f"SET allowed_directories = [{chemin_sql(dossier_source)}, {chemin_sql(dossier_sortie)}]")
    connexion.execute("SET enable_external_access = false")
    connexion.execute("SET lock_configuration = true")

    connexion.execute(FICHIER_OUTILS_SQL.read_text(encoding="utf-8"))
    # Lignes arrêtées après la lecture : doublons, références inconnues, règles entre tables.
    connexion.execute("""
        CREATE TABLE arrets (
            nom_table           VARCHAR,
            fichier_source      VARCHAR,
            numero_ligne_source BIGINT,
            statut              VARCHAR,
            regle               VARCHAR,
            detail              VARCHAR
        )""")
    # Une ligne par valeur corrigée.
    connexion.execute("""
        CREATE TABLE corrections (
            ordre_table         INTEGER,
            ordre_correction    INTEGER,
            nom_table           VARCHAR,
            fichier_source      VARCHAR,
            numero_ligne_source BIGINT,
            colonne             VARCHAR,
            valeur_avant        VARCHAR,
            valeur_apres        VARCHAR,
            regle               VARCHAR,
            ligne_source        VARCHAR
        )""")
    return connexion
