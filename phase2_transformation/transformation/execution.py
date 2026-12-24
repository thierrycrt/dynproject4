"""Exécution de la phase 2 : chargement des fichiers propres, requêtes SQL, export des tables.

Sécurité : pendant les requêtes SQL, DuckDB n'a plus le droit de lire ou d'écrire des fichiers
(enable_external_access = false, réglage verrouillé). Les requêtes ne travaillent que sur les tables chargées.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import duckdb
import pandas as pd

from . import prevision, reference_mises_en_avant, risque_rupture

DOSSIER_SQL = Path(__file__).resolve().parent.parent / "sql"
# Tables de la phase 1 utilisées par la phase 2 (dossier propre/).
TABLES_SOURCE = ["fournisseurs", "produits", "pharmacies", "emplacements", "assortiment", "diffusions", "inventaires",
                 "demarque", "commandes", "lignes_commande", "lignes_reception", "tickets", "lignes_tickets",
                 "manquants", "stock_initial", "dotations_gratuites", "tarifs_vente"]
# Seules les tables dont le nom commence ainsi sont exportées.
PREFIXES_EXPORTES = ("dim_", "fait_", "analyse_")
FORMAT_NOM_TABLE = re.compile(r"^[a-z_]{1,60}$")
FICHIER_DE_TRAVAIL = "transformation_en_cours.duckdb"
# Analyses reprises de la V2, écrites en Python (statistiques, scikit-learn, simulation).
# Elles lisent les tables faites par le SQL et écrivent leurs tables dans la base de travail.
ETAPES_PYTHON = [
    ("référence sans mise en avant", reference_mises_en_avant.executer),
    ("prévision des ventes", prevision.executer),
    ("risque de rupture", risque_rupture.executer),
]


def fichiers_sql() -> list[Path]:
    """Les fichiers SQL, dans l'ordre de leur numéro : 01_..., 02_..."""
    return sorted(DOSSIER_SQL.glob("[0-9][0-9]_*.sql"))


def charger_et_transformer(dossier_propre: Path, base_de_travail: Path, afficher=print) -> None:
    """Charge les fichiers Parquet propres, verrouille l'accès aux fichiers, puis lance les requêtes SQL."""
    connexion = duckdb.connect(str(base_de_travail))
    try:
        for nom_table in TABLES_SOURCE:
            dossier_table = dossier_propre / nom_table
            if not any(dossier_table.glob("*.parquet")):
                raise FileNotFoundError(f"table propre absente : {dossier_table}")
            # Un fichier Parquet par mois. Les valeurs sont en texte :
            # le typage est fait, de façon visible, dans 01_preparation.sql.
            connexion.read_parquet(str(dossier_table / "*.parquet")).create(f"brut_{nom_table}")
        connexion.execute("SET enable_external_access = false")
        connexion.execute("SET lock_configuration = true")
        for fichier in fichiers_sql():
            debut = time.time()
            connexion.execute(fichier.read_text(encoding="utf-8"))
            afficher(f"  {fichier.name:<34} {time.time() - debut:5.1f} s")
    finally:
        connexion.close()


def executer_etapes_python(base_de_travail: Path, afficher=print) -> None:
    """Les analyses en Python : elles ne travaillent que dans la base de travail (aucun fichier lu ni écrit)."""
    connexion = duckdb.connect(str(base_de_travail))
    try:
        connexion.execute("SET enable_external_access = false")
        for nom_etape, fonction in ETAPES_PYTHON:
            debut = time.time()
            fonction(connexion, afficher)
            afficher(f"  {nom_etape:<34} {time.time() - debut:5.1f} s")
    finally:
        connexion.close()


def exporter_tables(base_de_travail: Path, dossier_sortie: Path) -> pd.DataFrame:
    """Exporte chaque table dim_, fait_ et analyse_ en Parquet ; les analyses aussi en CSV (lisibles dans Excel).

    Renvoie le dictionnaire des données : une ligne par colonne exportée.
    """
    connexion = duckdb.connect(str(base_de_travail), read_only=True)
    lignes_dictionnaire = []
    try:
        noms_tables = [nom for (nom,) in connexion.sql(
            "SELECT table_name FROM information_schema.tables ORDER BY table_name").fetchall()
            if nom.startswith(PREFIXES_EXPORTES)]
        for nom_table in noms_tables:
            if not FORMAT_NOM_TABLE.match(nom_table):
                raise ValueError(f"nom de table inattendu : {nom_table!r}")
            sous_dossier = dossier_sortie / ("analyses" if nom_table.startswith("analyse_") else "etoile")
            sous_dossier.mkdir(parents=True, exist_ok=True)
            table = connexion.table(nom_table)
            table.write_parquet(str(sous_dossier / f"{nom_table}.parquet"))
            if nom_table.startswith("analyse_"):
                table.df().to_csv(sous_dossier / f"{nom_table}.csv", sep=";", decimal=",", index=False, encoding="utf-8")
            nombre_lignes = connexion.sql(f"SELECT COUNT(*) FROM {nom_table}").fetchall()[0][0]
            for nom_colonne, type_colonne in zip(table.columns, table.types):
                lignes_dictionnaire.append({"table": nom_table, "colonne": nom_colonne, "type": str(type_colonne),
                                            "nombre_lignes_table": nombre_lignes})
    finally:
        connexion.close()
    return pd.DataFrame(lignes_dictionnaire)


def executer_phase2(dossier_controle: Path, dossier_sortie: Path, afficher=print) -> dict:
    heure_depart = time.time()
    dossier_controle, dossier_sortie = Path(dossier_controle).resolve(), Path(dossier_sortie).resolve()
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    base_de_travail = dossier_sortie / FICHIER_DE_TRAVAIL
    base_de_travail.unlink(missing_ok=True)
    try:
        charger_et_transformer(dossier_controle / "propre", base_de_travail, afficher)
        executer_etapes_python(base_de_travail, afficher)
        dictionnaire = exporter_tables(base_de_travail, dossier_sortie)
    finally:
        base_de_travail.unlink(missing_ok=True)
        Path(str(base_de_travail) + ".wal").unlink(missing_ok=True)
    dictionnaire.to_csv(dossier_sortie / "dictionnaire_des_donnees.csv", sep=";", index=False, encoding="utf-8")
    tables = dictionnaire.groupby("table").nombre_lignes_table.first().astype(int).to_dict()
    manifeste = {"dossier_controle": str(dossier_controle), "tables": tables,
                 "duree_secondes": round(time.time() - heure_depart, 1)}
    (dossier_sortie / "manifeste.json").write_text(json.dumps(manifeste, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifeste
