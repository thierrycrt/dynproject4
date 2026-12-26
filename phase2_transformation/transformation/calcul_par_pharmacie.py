"""Analyses en Python, pharmacie par pharmacie, sur plusieurs cœurs.

Chaque pharmacie est indépendante des autres. On peut donc :
  * ne lire que les données d'une pharmacie à la fois : la mémoire ne dépend plus du nombre de pharmacies ;
  * répartir les pharmacies entre plusieurs processus Python.

Les processus lisent la base de travail en lecture seule. Le programme principal reçoit les résultats
et les écrit dans une seconde base : DuckDB n'accepte pas de lecteurs dans une base ouverte en écriture.
Le résultat ne dépend pas du nombre de processus.
"""
from __future__ import annotations

import multiprocessing
import os
import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import polars as pl
from threadpoolctl import threadpool_limits

from . import prevision, reference_mises_en_avant, risque_rupture
from .base_de_travail import ouvrir_base, verrouiller

ETAPES_PYTHON = [
    ("référence sans mise en avant", reference_mises_en_avant),
    ("prévision des ventes", prevision),
    ("risque de rupture", risque_rupture),
]
# Chaque processus lit peu de données : 1 Go suffit largement à DuckDB.
MEMOIRE_PAR_PROCESSUS_GO = 1
SECONDES_ENTRE_DEUX_MESSAGES = 30

# Connexion de lecture d'un processus : ouverte une seule fois, au démarrage du processus.
_connexions_de_lecture: dict[str, object] = {}


def nombre_de_processus(demande: int | None, nombre_pharmacies: int) -> int:
    """Le nombre demandé, ou un processus par cœur ; jamais plus que de pharmacies."""
    return max(1, min(demande or os.cpu_count() or 1, nombre_pharmacies))


def preparer_processus(base_de_travail: Path, dossier_temporaire: Path) -> None:
    """Exécuté une fois par processus : ouvre la base en lecture seule et n'utilise qu'un cœur."""
    connexion = ouvrir_base(base_de_travail, dossier_temporaire, MEMOIRE_PAR_PROCESSUS_GO, lecture_seule=True)
    connexion.execute("SET threads = 1")
    verrouiller(connexion)
    _connexions_de_lecture["base"] = connexion


def calculer_une_pharmacie(code_pharmacie: str) -> tuple[dict[str, pl.DataFrame], dict[str, float]]:
    """Toutes les analyses d'une pharmacie : ({nom de table: lignes}, {nom d'étape: durée})."""
    tables, durees = {}, {}
    # Un seul cœur par processus : les processus se partagent déjà les cœurs.
    with threadpool_limits(limits=1):
        for nom_etape, module in ETAPES_PYTHON:
            debut = time.time()
            tables.update(module.calculer(_connexions_de_lecture["base"], code_pharmacie))
            durees[nom_etape] = time.time() - debut
    return tables, durees


@contextmanager
def un_coeur_par_processus():
    """Les processus lancés ici n'utilisent qu'un cœur pour Polars : ils se partagent déjà les cœurs."""
    ancienne_valeur = os.environ.get("POLARS_MAX_THREADS")
    os.environ["POLARS_MAX_THREADS"] = "1"
    try:
        yield
    finally:
        if ancienne_valeur is None:
            del os.environ["POLARS_MAX_THREADS"]
        else:
            os.environ["POLARS_MAX_THREADS"] = ancienne_valeur


def resultats_des_pharmacies(codes_pharmacies: list[str], base_de_travail: Path, dossier_temporaire: Path,
                             processus: int):
    """Donne les résultats de chaque pharmacie, dans l'ordre des codes."""
    if processus == 1:
        preparer_processus(base_de_travail, dossier_temporaire)
        try:
            yield from map(calculer_une_pharmacie, codes_pharmacies)
        finally:
            _connexions_de_lecture.pop("base").close()
        return
    # Mode « spawn » : des processus Python neufs, comme sous Windows, sur tous les systèmes.
    groupe = ProcessPoolExecutor(processus, mp_context=multiprocessing.get_context("spawn"),
                                 initializer=preparer_processus, initargs=(base_de_travail, dossier_temporaire))
    try:
        # Quelques pharmacies d'avance seulement : les résultats ne s'accumulent pas en mémoire.
        en_attente = deque()
        for code_pharmacie in codes_pharmacies:
            with un_coeur_par_processus():        # les processus démarrent au premier « submit »
                en_attente.append(groupe.submit(calculer_une_pharmacie, code_pharmacie))
            if len(en_attente) >= 3 * processus:
                yield en_attente.popleft().result()
        while en_attente:
            yield en_attente.popleft().result()
    finally:
        groupe.shutdown(wait=True, cancel_futures=True)


def creer_tables(connexion) -> None:
    """Crée les tables de résultats, vides, avec leurs colonnes et leurs types."""
    for _, module in ETAPES_PYTHON:
        for nom_table, colonnes in module.TABLES_PRODUITES.items():
            definition = ", ".join(f"{nom_colonne} {type_colonne}" for nom_colonne, type_colonne in colonnes.items())
            connexion.execute(f"CREATE TABLE {nom_table} ({definition})")


def enregistrer(connexion, nom_table: str, code_pharmacie: str, lignes: pl.DataFrame) -> None:
    """Ajoute les lignes d'une pharmacie à une table de résultats."""
    if lignes.is_empty():
        return
    lignes = lignes.with_columns(pl.lit(code_pharmacie).alias("code_pharmacie"))
    connexion.register("lignes_a_ajouter", lignes)
    connexion.execute(f"INSERT INTO {nom_table} BY NAME SELECT * FROM lignes_a_ajouter")
    connexion.unregister("lignes_a_ajouter")


def calculer_toutes_les_pharmacies(base_de_travail: Path, base_des_resultats: Path, dossier_temporaire: Path,
                                   nombre_processus: int | None = None, afficher=print) -> None:
    """Lance les analyses de toutes les pharmacies et écrit leurs tables dans base_des_resultats."""
    lecture = ouvrir_base(base_de_travail, dossier_temporaire, MEMOIRE_PAR_PROCESSUS_GO, lecture_seule=True)
    codes_pharmacies = [code for (code,) in lecture.execute(
        "SELECT DISTINCT code_pharmacie FROM dim_assortiment ORDER BY code_pharmacie").fetchall()]
    lecture.close()

    processus = nombre_de_processus(nombre_processus, len(codes_pharmacies))
    afficher(f"  analyses de {len(codes_pharmacies)} pharmacies, {processus} à la fois")
    ecriture = ouvrir_base(base_des_resultats, dossier_temporaire, MEMOIRE_PAR_PROCESSUS_GO)
    try:
        verrouiller(ecriture)
        creer_tables(ecriture)
        durees_totales = {nom_etape: 0.0 for nom_etape, _ in ETAPES_PYTHON}
        pharmacies_sans_prevision = 0
        depart = dernier_message = time.time()
        resultats = resultats_des_pharmacies(codes_pharmacies, base_de_travail, dossier_temporaire, processus)
        for numero, (code_pharmacie, (tables, durees)) in enumerate(zip(codes_pharmacies, resultats), start=1):
            for nom_table, lignes in tables.items():
                enregistrer(ecriture, nom_table, code_pharmacie, lignes)
            for nom_etape, duree in durees.items():
                durees_totales[nom_etape] += duree
            pharmacies_sans_prevision += "analyse_prevision_ventes" not in tables
            if time.time() - dernier_message >= SECONDES_ENTRE_DEUX_MESSAGES:
                dernier_message = time.time()
                reste_minutes = (dernier_message - depart) / numero * (len(codes_pharmacies) - numero) / 60
                afficher(f"    {numero} / {len(codes_pharmacies)} pharmacies, reste environ {reste_minutes:.0f} min")
        for nom_etape, duree in durees_totales.items():
            afficher(f"    {nom_etape:<32} {duree:7.1f} s de calcul, tous processus réunis")
        if pharmacies_sans_prevision:
            afficher(f"    prévision ignorée pour {pharmacies_sans_prevision} pharmacies : "
                     f"il faut au moins {prevision.SEMAINES_MINIMUM} semaines d'historique")
    finally:
        ecriture.close()
