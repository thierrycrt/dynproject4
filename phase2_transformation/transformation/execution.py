"""Exécution de la phase 2 : chargement des fichiers propres, requêtes SQL, export des tables.

Mémoire : DuckDB est limité à la moitié de la mémoire de l'ordinateur (réglable). Les grosses tables sont
remplies par lots de pharmacies, et les analyses en Python lisent une pharmacie à la fois.

Sécurité : pendant les requêtes SQL, DuckDB n'a accès qu'au dossier propre/ de la phase 1
(allowed_directories, enable_external_access = false, réglages verrouillés).
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

import polars as pl
import polars.selectors as colonnes_de_type

from .base_de_travail import chemin_sql, ouvrir_base, verrouiller
from .calcul_par_pharmacie import calculer_toutes_les_pharmacies

DOSSIER_SQL = Path(__file__).resolve().parent.parent / "sql"
# Tables de la phase 1 utilisées par la phase 2 (dossier propre/).
TABLES_SOURCE = ["fournisseurs", "produits", "pharmacies", "emplacements", "assortiment", "diffusions", "inventaires",
                 "demarque", "commandes", "lignes_commande", "lignes_reception", "tickets", "lignes_tickets",
                 "manquants", "stock_initial", "dotations_gratuites", "tarifs_vente"]
# Seules les tables dont le nom commence ainsi sont exportées.
PREFIXES_EXPORTES = ("dim_", "fait_", "analyse_")
FORMAT_NOM_TABLE = re.compile(r"^[a-z_]{1,60}$")
# Fichiers de travail, effacés à la fin.
FICHIER_DE_TRAVAIL = "transformation_en_cours.duckdb"
FICHIER_DES_RESULTATS = "analyses_en_cours.duckdb"
DOSSIER_SURPLUS_MEMOIRE = "surplus_memoire"
# Les fichiers SQL dont le nom finit ainsi sont lancés une fois par lot de pharmacies.
FIN_DU_NOM_PAR_LOT = "_par_lot.sql"
PHARMACIES_PAR_LOT = 50


def fichiers_sql() -> list[Path]:
    """Les fichiers SQL, dans l'ordre de leur numéro : 01_..., 02_..."""
    return sorted(DOSSIER_SQL.glob("[0-9][0-9]_*.sql"))


def lots_de_pharmacies(connexion) -> list[list[str]]:
    """Les codes des pharmacies, dans l'ordre, par lots de PHARMACIES_PAR_LOT."""
    codes = [code for (code,) in connexion.execute(
        "SELECT code_pharmacie FROM preparation_pharmacies ORDER BY code_pharmacie").fetchall()]
    return [codes[debut:debut + PHARMACIES_PAR_LOT] for debut in range(0, len(codes), PHARMACIES_PAR_LOT)]


def lancer_par_lot(connexion, requetes: str) -> None:
    """Lance les requêtes une fois par lot. La table lot_de_pharmacies contient le lot en cours."""
    for lot in lots_de_pharmacies(connexion):
        connexion.execute("CREATE OR REPLACE TABLE lot_de_pharmacies AS SELECT unnest($codes) AS code_pharmacie",
                          {"codes": lot})
        connexion.execute(requetes)
    connexion.execute("DROP TABLE IF EXISTS lot_de_pharmacies")


def charger_et_transformer(dossier_propre: Path, base_de_travail: Path, afficher=print,
                           memoire_max_go: int | None = None) -> None:
    """Relie les fichiers Parquet propres, verrouille l'accès aux autres fichiers, puis lance les requêtes SQL."""
    connexion = ouvrir_base(base_de_travail, base_de_travail.parent / DOSSIER_SURPLUS_MEMOIRE, memoire_max_go)
    try:
        for nom_table in TABLES_SOURCE:
            dossier_table = dossier_propre / nom_table
            if not any(dossier_table.glob("*.parquet")):
                raise FileNotFoundError(f"table propre absente : {dossier_table}")
            # Une vue, pas une copie : DuckDB lit les fichiers au moment des requêtes.
            # Un fichier Parquet par mois. Les valeurs sont en texte :
            # le typage est fait, de façon visible, dans 01_preparation.sql.
            connexion.execute(f"CREATE VIEW brut_{nom_table} AS "
                              f"SELECT * FROM read_parquet({chemin_sql(dossier_table / '*.parquet')})")
        verrouiller(connexion, dossier_propre)
        for fichier in fichiers_sql():
            debut = time.time()
            requetes = fichier.read_text(encoding="utf-8")
            if fichier.name.endswith(FIN_DU_NOM_PAR_LOT):
                lancer_par_lot(connexion, requetes)
            else:
                connexion.execute(requetes)
            afficher(f"  {fichier.name:<34} {time.time() - debut:5.1f} s")
    finally:
        connexion.close()


def ecrire_csv(fichier_parquet: Path, fichier_csv: Path) -> None:
    """Recopie un fichier Parquet en CSV lisible dans Excel : « ; », virgule décimale, vrai/faux en True/False.

    Polars lit et écrit morceau par morceau : une grande table ne remplit pas la mémoire.
    """
    (pl.scan_parquet(fichier_parquet)
     .with_columns(colonnes_de_type.decimal().cast(pl.Float64))
     .with_columns(colonnes_de_type.boolean().replace_strict({True: "True", False: "False"}, return_dtype=pl.String),
                   colonnes_de_type.string().replace("", None))        # un texte vide s'écrit sans guillemets
     .sink_csv(fichier_csv, separator=";", decimal_comma=True))


def exporter_tables(base: Path, dossier_sortie: Path, memoire_max_go: int | None = None) -> list[dict]:
    """Exporte chaque table dim_, fait_ et analyse_ en Parquet ; les analyses aussi en CSV (lisibles dans Excel).

    Renvoie le dictionnaire des données : une ligne par colonne exportée.
    """
    connexion = ouvrir_base(base, dossier_sortie / DOSSIER_SURPLUS_MEMOIRE, memoire_max_go, lecture_seule=True)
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
            fichier_parquet = sous_dossier / f"{nom_table}.parquet"
            table.write_parquet(str(fichier_parquet))
            if nom_table.startswith("analyse_"):
                ecrire_csv(fichier_parquet, fichier_parquet.with_suffix(".csv"))
            nombre_lignes = connexion.sql(f"SELECT COUNT(*) FROM {nom_table}").fetchall()[0][0]
            for nom_colonne, type_colonne in zip(table.columns, table.types):
                lignes_dictionnaire.append({"table": nom_table, "colonne": nom_colonne, "type": str(type_colonne),
                                            "nombre_lignes_table": nombre_lignes})
    finally:
        connexion.close()
    return lignes_dictionnaire


def effacer_fichiers_de_travail(dossier_sortie: Path) -> None:
    """Efface les bases de travail et le surplus de mémoire, y compris ceux d'un lancement interrompu."""
    for nom in (FICHIER_DE_TRAVAIL, FICHIER_DES_RESULTATS):
        (dossier_sortie / nom).unlink(missing_ok=True)
        (dossier_sortie / f"{nom}.wal").unlink(missing_ok=True)
    surplus = dossier_sortie / DOSSIER_SURPLUS_MEMOIRE
    if surplus.is_dir() and not surplus.is_symlink():
        shutil.rmtree(surplus)


def executer_phase2(dossier_controle: Path, dossier_sortie: Path, afficher=print,
                    memoire_max_go: int | None = None, nombre_processus: int | None = None) -> dict:
    heure_depart = time.time()
    dossier_controle, dossier_sortie = Path(dossier_controle).resolve(), Path(dossier_sortie).resolve()
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    base_de_travail = dossier_sortie / FICHIER_DE_TRAVAIL
    base_des_resultats = dossier_sortie / FICHIER_DES_RESULTATS
    effacer_fichiers_de_travail(dossier_sortie)
    try:
        charger_et_transformer(dossier_controle / "propre", base_de_travail, afficher, memoire_max_go)
        calculer_toutes_les_pharmacies(base_de_travail, base_des_resultats, dossier_sortie / DOSSIER_SURPLUS_MEMOIRE,
                                       nombre_processus, afficher)
        debut = time.time()
        lignes_dictionnaire = []
        for base in (base_de_travail, base_des_resultats):
            lignes_dictionnaire += exporter_tables(base, dossier_sortie, memoire_max_go)
        # Tables par ordre alphabétique ; les colonnes gardent leur ordre dans chaque table.
        dictionnaire = pl.DataFrame(sorted(lignes_dictionnaire, key=lambda ligne: ligne["table"]))
        afficher(f"  {'export des tables':<34} {time.time() - debut:5.1f} s")
    finally:
        effacer_fichiers_de_travail(dossier_sortie)
    dictionnaire.write_csv(dossier_sortie / "dictionnaire_des_donnees.csv", separator=";")
    tables = dict(dictionnaire.select("table", "nombre_lignes_table").unique(maintain_order=True).iter_rows())
    manifeste = {"dossier_controle": str(dossier_controle), "tables": tables,
                 "duree_secondes": round(time.time() - heure_depart, 1)}
    (dossier_sortie / "manifeste.json").write_text(json.dumps(manifeste, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifeste
