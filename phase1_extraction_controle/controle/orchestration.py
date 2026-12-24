"""Enchaînement de la phase 1 : contrôle de toutes les tables, puis écriture des résultats."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb

from .base_de_travail import chemin_sql, ouvrir_base_de_travail, texte_sql
from .rapport import compter_par_regle, ecrire_rapport_html, resumer
from .regles import ISOLE, PROPRE, REJETE
from .schemas import TABLES
from .traitement import ControleTable

# Fichiers de travail, effacés à la fin du contrôle.
DOSSIER_EN_COURS = "en_cours"
SOUS_DOSSIERS_SORTIE = ("propre", "isoles", "quarantaine", DOSSIER_EN_COURS)
FORMAT_NOM_TABLE = re.compile(r"^[a-z_]{1,60}$")
FORMAT_NOM_FICHIER = re.compile(r"^[A-Za-z0-9_\-]{1,100}$")
FORMAT_CSV = "(FORMAT CSV, HEADER, DELIMITER ';')"
# Empreintes : les fichiers sont lus par morceaux, quelques fichiers à la fois.
TAILLE_MORCEAU_OCTETS = 4 * 1024 * 1024
NOMBRE_FICHIERS_EN_PARALLELE = 4


def empreinte_du_fichier(fichier: Path) -> str:
    """Empreinte SHA-256 d'un fichier, lu morceau par morceau : la mémoire utilisée reste petite."""
    calcul = hashlib.sha256()
    with open(fichier, "rb") as lecture:
        while morceau := lecture.read(TAILLE_MORCEAU_OCTETS):
            calcul.update(morceau)
    return calcul.hexdigest()


def empreintes_des_fichiers(dossier: Path) -> dict[str, str]:
    """Empreinte SHA-256 de chaque fichier CSV source : preuve qu'ils n'ont pas changé."""
    # La vérité terrain n'est jamais lue par la phase 1.
    fichiers = [fichier for fichier in sorted(dossier.rglob("*.csv")) if "_verite_terrain" not in fichier.parts]
    with ThreadPoolExecutor(max_workers=NOMBRE_FICHIERS_EN_PARALLELE) as equipe:
        empreintes = list(equipe.map(empreinte_du_fichier, fichiers))
    return {fichier.relative_to(dossier).as_posix(): empreinte for fichier, empreinte in zip(fichiers, empreintes)}


def controler_jeu(connexion: duckdb.DuckDBPyConnection, dossier_source: Path, dossier_en_cours: Path,
                  date_extraction: dt.date, afficher=print) -> dict[str, ControleTable]:
    """Contrôle toutes les tables, dans l'ordre des dépendances."""
    controles: dict[str, ControleTable] = {}
    for ordre_table, table in enumerate(TABLES):
        heure_depart = time.time()
        controle = ControleTable(connexion, table, ordre_table, dossier_source, dossier_en_cours)
        controle.lire_et_controler_les_lignes(date_extraction)
        controle.controler_doublons()
        if table.nom == "produits":
            controle.controler_ean_en_double()
        controle.controler_references(controles)
        if table.nom == "lignes_reception":
            controle.controler_surlivraison(controles["lignes_commande"])
        if table.nom == "lignes_tickets":
            # Un ticket dont aucune ligne n'est gardée est rejeté.
            controles["tickets"].rejeter_si_absent(controle, ("code_ticket",), ("code_ticket",),
                                                   "TICKET_SANS_LIGNE_VALIDE", "aucune ligne valide pour ce ticket")
        controles[table.nom] = controle
        nombre_par_statut = compter_par_regle(connexion, controle).groupby("statut").nombre_lignes.sum()
        afficher(f"  {table.nom:<28} {nombre_par_statut.sum():>11} lignes  "
                 f"{nombre_par_statut.get(REJETE, 0):>8} rejetées  {nombre_par_statut.get(ISOLE, 0):>8} isolées  "
                 f"{time.time() - heure_depart:7.1f} s")
    return controles


def preparer_chemin(dossier_sortie: Path, sous_dossier: str, nom_table: str, nom_fichier: str) -> Path:
    """Chemin d'un fichier de sortie, avec des noms contrôlés."""
    if sous_dossier not in SOUS_DOSSIERS_SORTIE or not FORMAT_NOM_TABLE.match(nom_table):
        raise ValueError("nom de sortie non autorisé")
    nom, extension = nom_fichier.rsplit(".", 1)
    if not FORMAT_NOM_FICHIER.match(nom) or extension not in ("csv", "parquet"):
        raise ValueError(f"nom de fichier non autorisé : {nom_fichier!r}")
    # Données propres : un dossier par table. Autres sorties : un fichier par table.
    dossier = dossier_sortie / sous_dossier / nom_table if extension == "parquet" else dossier_sortie / sous_dossier
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier / nom_fichier


def ecrire_lignes_propres(connexion: duckdb.DuckDBPyConnection, controle: ControleTable, dossier_sortie: Path) -> None:
    """Écrit propre/<table>/<fichier>.parquet : un fichier par fichier source, toutes les valeurs en texte."""
    for fichier in controle.fichiers:
        chemin = preparer_chemin(dossier_sortie, "propre", controle.table.nom, f"{fichier.chemin.stem}.parquet")
        connexion.execute(f"""
            COPY (
                SELECT {", ".join(controle.colonnes)}
                FROM {controle.vue}
                WHERE fichier_source = {texte_sql(fichier.nom_relatif)} AND statut = {texte_sql(PROPRE)}
                ORDER BY numero_ligne_source    -- même ordre que dans le fichier source
            ) TO {chemin_sql(chemin)} (FORMAT PARQUET, COMPRESSION ZSTD)""")


def ecrire_lignes_arretees(connexion: duckdb.DuckDBPyConnection, controle: ControleTable, dossier_sortie: Path,
                           statut: str, sous_dossier: str) -> None:
    """Écrit isoles/<table>.csv ou quarantaine/<table>.csv, avec la règle et le texte d'origine."""
    chemin = preparer_chemin(dossier_sortie, sous_dossier, controle.table.nom, f"{controle.table.nom}.csv")
    # NULLIF : une valeur vide est écrite sans guillemets.
    colonnes = ", ".join(f"NULLIF({colonne}, '') AS {colonne}" for colonne in controle.colonnes)
    connexion.execute(f"""
        COPY (
            SELECT {colonnes}, fichier_source, numero_ligne_source, regle, detail,
                   -- Une ligne jamais corrigée a gardé ses valeurs d'origine : son texte se reconstruit.
                   COALESCE(ligne_source, concat_ws(';', {", ".join(controle.colonnes)})) AS ligne_source
            FROM {controle.vue}
            WHERE statut = {texte_sql(statut)}
            ORDER BY fichier_source, numero_ligne_source
        ) TO {chemin_sql(chemin)} {FORMAT_CSV}""")


def ecrire_corrections(connexion: duckdb.DuckDBPyConnection, dossier_sortie: Path) -> None:
    """Écrit corrections.csv : une ligne par valeur corrigée."""
    connexion.execute(f"""
        COPY (
            SELECT nom_table AS "table", fichier_source, numero_ligne_source, colonne,
                   NULLIF(valeur_avant, '') AS valeur_avant, NULLIF(valeur_apres, '') AS valeur_apres,
                   regle, ligne_source
            FROM corrections
            ORDER BY ordre_table, ordre_correction, fichier_source, numero_ligne_source
        ) TO {chemin_sql(dossier_sortie / "corrections.csv")} {FORMAT_CSV}""")


def ecrire_resultats(connexion: duckdb.DuckDBPyConnection, controles: dict[str, ControleTable], dossier_sortie: Path,
                     date_extraction: dt.date) -> dict[str, int]:
    """Écrit tous les fichiers de résultats et renvoie les totaux."""
    comptes_par_table = {nom: compter_par_regle(connexion, controle) for nom, controle in controles.items()}
    for nom, controle in controles.items():
        ecrire_lignes_propres(connexion, controle, dossier_sortie)
        statuts_presents = set(comptes_par_table[nom].statut)
        if ISOLE in statuts_presents:
            ecrire_lignes_arretees(connexion, controle, dossier_sortie, ISOLE, "isoles")
        if REJETE in statuts_presents:
            ecrire_lignes_arretees(connexion, controle, dossier_sortie, REJETE, "quarantaine")
    ecrire_corrections(connexion, dossier_sortie)

    par_table, par_regle = resumer(connexion, comptes_par_table)
    par_table.to_csv(dossier_sortie / "resume_par_table.csv", sep=";", index=False, encoding="utf-8")
    par_regle.to_csv(dossier_sortie / "resume_par_regle.csv", sep=";", index=False, encoding="utf-8")
    ecrire_rapport_html(connexion, dossier_sortie / "rapport_qualite.html", par_table, par_regle, controles,
                        date_extraction)
    return {
        "lignes_lues": int(par_table.lignes_lues.sum()),
        "lignes_propres": int(par_table.lignes_propres.sum()),
        "lignes_isolees": int(par_table.lignes_isolees.sum()),
        "lignes_rejetees": int(par_table.lignes_rejetees.sum()),
        "valeurs_corrigees": int(par_table.valeurs_corrigees.sum()),
    }


def executer_phase1(dossier_source: Path, dossier_sortie: Path, date_extraction: dt.date, afficher=print,
                    memoire_max_go: int | None = None) -> dict:
    """Contrôle le jeu source et écrit : propre/, isoles/, quarantaine/, corrections, rapport qualité."""
    heure_depart = time.time()
    dossier_source, dossier_sortie = Path(dossier_source).resolve(), Path(dossier_sortie).resolve()
    empreintes_avant = empreintes_des_fichiers(dossier_source)
    afficher(f"  empreintes des {len(empreintes_avant)} fichiers source : {time.time() - heure_depart:.1f} s")

    dossier_en_cours = dossier_sortie / DOSSIER_EN_COURS
    dossier_en_cours.mkdir(parents=True)        # refuse un ancien dossier : ses lignes se mélangeraient
    try:
        connexion = ouvrir_base_de_travail(dossier_source, dossier_sortie, dossier_en_cours / "surplus_memoire",
                                           memoire_max_go)
        try:
            controles = controler_jeu(connexion, dossier_source, dossier_en_cours, date_extraction, afficher)
            heure_ecriture = time.time()
            totaux = ecrire_resultats(connexion, controles, dossier_sortie, date_extraction)
            afficher(f"  écriture des résultats : {time.time() - heure_ecriture:.1f} s")
        finally:
            connexion.close()
    finally:
        shutil.rmtree(dossier_en_cours, ignore_errors=True)

    # Les fichiers source ne doivent pas avoir changé.
    if empreintes_des_fichiers(dossier_source) != empreintes_avant:
        raise RuntimeError("les fichiers source ont changé pendant le contrôle")
    manifeste = {
        "dossier_source": str(dossier_source),
        "date_extraction": date_extraction.isoformat(),
        "duree_secondes": round(time.time() - heure_depart, 1),
        **totaux,
        "empreintes_source_sha256": empreintes_avant,
    }
    (dossier_sortie / "manifeste.json").write_text(json.dumps(manifeste, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifeste
