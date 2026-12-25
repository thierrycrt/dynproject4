"""Chargement des tables de la phase 2 (et du résumé qualité de la phase 1) dans une base DuckDB.

La base est d'abord construite dans un fichier temporaire, vérifiée, puis mise à sa place.
Le tableau de bord ne voit donc jamais une base à moitié chargée.

Mémoire : DuckDB est limité à 4 Go (réglable), même si les tables sont plus grosses.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path

import duckdb

FORMAT_NOM_TABLE = re.compile(r"^[a-z_]{1,60}$")
# Fichiers de la phase 1 chargés pour l'onglet « qualité des données ».
FICHIERS_QUALITE = {"qualite_par_table": "resume_par_table.csv", "qualite_par_regle": "resume_par_regle.csv"}
# Copier les tables demande peu de mémoire : 4 Go suffisent, même pour des centaines de millions de lignes.
# Sans limite, DuckDB prend jusqu'à 80 % de la mémoire de l'ordinateur, sans aller plus vite.
MEMOIRE_PAR_DEFAUT_GO = 4


def tables_de_l_entrepot(dossier_entrepot: Path) -> dict[str, Path]:
    """Nom de table -> fichier Parquet, pour toutes les tables de la phase 2."""
    tables = {}
    for fichier in sorted(dossier_entrepot.glob("*/*.parquet")):
        if not FORMAT_NOM_TABLE.match(fichier.stem):
            raise ValueError(f"nom de table inattendu : {fichier.name}")
        tables[fichier.stem] = fichier
    if not tables:
        raise FileNotFoundError(f"aucune table Parquet dans {dossier_entrepot}")
    return tables


def effacer_base_temporaire(chemin_temporaire: Path) -> None:
    """Efface la base en construction et son journal."""
    chemin_temporaire.unlink(missing_ok=True)
    Path(str(chemin_temporaire) + ".wal").unlink(missing_ok=True)


def charger_base(dossier_entrepot: Path, dossier_controle: Path | None, chemin_base: Path, afficher=print,
                 memoire_max_go: int = MEMOIRE_PAR_DEFAUT_GO) -> dict:
    """Construit la base complète et renvoie un résumé du chargement."""
    heure_depart = time.time()
    dossier_entrepot = Path(dossier_entrepot).resolve()
    chemin_base = Path(chemin_base).resolve()
    chemin_temporaire = chemin_base.with_name(chemin_base.name + ".en_cours")
    effacer_base_temporaire(chemin_temporaire)
    tables = tables_de_l_entrepot(dossier_entrepot)
    manifeste_phase2 = json.loads((dossier_entrepot / "manifeste.json").read_text(encoding="utf-8"))

    connexion = duckdb.connect(str(chemin_temporaire))
    chargement_complet = False
    try:
        connexion.execute(f"SET memory_limit = '{int(memoire_max_go)}GB'")
        for nom_table, fichier in tables.items():
            connexion.read_parquet(str(fichier)).create(nom_table)
            nombre_lignes = connexion.sql(f"SELECT COUNT(*) FROM {nom_table}").fetchall()[0][0]
            # Vérification : autant de lignes que ce que la phase 2 a annoncé.
            attendu = manifeste_phase2["tables"].get(nom_table)
            if attendu is not None and attendu != nombre_lignes:
                raise ValueError(f"{nom_table} : {nombre_lignes} lignes chargées, {attendu} attendues")
            afficher(f"  {nom_table:<40} {nombre_lignes:>10} lignes")

        tables_qualite = []
        if dossier_controle is not None:
            for nom_table, nom_fichier in FICHIERS_QUALITE.items():
                fichier = Path(dossier_controle).resolve() / nom_fichier
                if fichier.is_file():
                    connexion.read_csv(str(fichier), sep=";", header=True).create(nom_table)
                    tables_qualite.append(nom_table)

        # Informations sur le chargement, affichées dans le tableau de bord.
        connexion.sql("""
            CREATE TABLE informations_chargement (
                date_chargement TIMESTAMP, dossier_entrepot VARCHAR, nombre_tables INTEGER)""")
        connexion.execute("INSERT INTO informations_chargement VALUES (?, ?, ?)",
                          [dt.datetime.now().replace(microsecond=0), str(dossier_entrepot), len(tables)])
        chargement_complet = True
    finally:
        connexion.close()
        # En cas d'échec, la base incomplète est effacée : elle peut occuper des dizaines de Go.
        if not chargement_complet:
            effacer_base_temporaire(chemin_temporaire)

    # La nouvelle base remplace l'ancienne d'un seul coup.
    chemin_temporaire.replace(chemin_base)
    Path(str(chemin_temporaire) + ".wal").unlink(missing_ok=True)
    return {"base": str(chemin_base), "tables": len(tables), "tables_qualite": tables_qualite,
            "duree_secondes": round(time.time() - heure_depart, 1)}
