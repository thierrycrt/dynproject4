"""Enchaînement de la phase 1 : contrôle de toutes les tables, puis écriture des résultats."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
from pathlib import Path

import pandas as pd

from .rapport import ecrire_rapport_html, resumer
from .schemas import TABLES
from .traitement import (ISOLE, PROPRE, REJETE, TableControlee, appliquer_corrections, controler_doublons,
                         controler_references, controler_regles_metier, controler_surlivraison,
                         controler_tickets_sans_ligne, controler_valeurs, lire_table)

SOUS_DOSSIERS_SORTIE = ("propre", "isoles", "quarantaine")
FORMAT_NOM_TABLE = re.compile(r"^[a-z_]{1,60}$")


def empreintes_des_fichiers(dossier: Path) -> dict[str, str]:
    """Empreinte SHA-256 de chaque fichier CSV source : preuve qu'ils n'ont pas changé."""
    empreintes = {}
    for fichier in sorted(dossier.rglob("*.csv")):
        if "_verite_terrain" in fichier.parts:
            continue        # la vérité terrain n'est jamais lue par la phase 1
        empreintes[fichier.relative_to(dossier).as_posix()] = hashlib.sha256(fichier.read_bytes()).hexdigest()
    return empreintes


def controler_jeu(dossier_source: Path, date_extraction: dt.date, afficher=print) -> dict[str, TableControlee]:
    """Contrôle toutes les tables, dans l'ordre des dépendances."""
    tables_controlees: dict[str, TableControlee] = {}
    # Codes produits utilisés par les pharmacies : servent à départager deux produits au même EAN.
    assortiment_brut = pd.read_csv(dossier_source / "referentiels" / "assortiment.csv", sep=";", dtype=str,
                                   keep_default_na=False, usecols=["code_produit"])
    codes_produits_utilises = set(assortiment_brut.code_produit.str.strip().str.upper())

    for table in TABLES:
        controlee = lire_table(dossier_source, table)
        appliquer_corrections(controlee)
        controler_valeurs(controlee)
        controler_regles_metier(controlee, date_extraction)
        controler_doublons(controlee, codes_produits_utilises)
        controler_references(controlee, tables_controlees)
        if table.nom == "lignes_reception":
            controler_surlivraison(controlee, tables_controlees["lignes_commande"])
        if table.nom == "lignes_tickets":
            controler_tickets_sans_ligne(tables_controlees["tickets"], controlee)
        tables_controlees[table.nom] = controlee
        statuts = controlee.lignes.statut.value_counts()
        afficher(f"  {table.nom:<28} {len(controlee.lignes):>9} lignes  "
                 f"{statuts.get(REJETE, 0):>6} rejetées  {statuts.get(ISOLE, 0):>4} isolées")
    return tables_controlees


def ecrire_table(dossier: Path, sous_dossier: str, nom_table: str, contenu: pd.DataFrame) -> None:
    """Écrit un CSV dans dossier/sous_dossier, avec un nom contrôlé."""
    if sous_dossier not in SOUS_DOSSIERS_SORTIE or not FORMAT_NOM_TABLE.match(nom_table):
        raise ValueError("nom de sortie non autorisé")
    chemin = dossier / sous_dossier / f"{nom_table}.csv"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    contenu.to_csv(chemin, sep=";", index=False, encoding="utf-8")


def executer_phase1(dossier_source: Path, dossier_sortie: Path, date_extraction: dt.date, afficher=print) -> dict:
    """Contrôle le jeu source et écrit : propre/, isoles/, quarantaine/, corrections, rapport qualité."""
    heure_depart = time.time()
    dossier_source, dossier_sortie = Path(dossier_source).resolve(), Path(dossier_sortie).resolve()
    empreintes_avant = empreintes_des_fichiers(dossier_source)

    tables_controlees = controler_jeu(dossier_source, date_extraction, afficher)

    colonnes_quarantaine = ["fichier_source", "numero_ligne_source", "regle", "detail", "ligne_source"]
    toutes_corrections = []
    for nom, controlee in tables_controlees.items():
        lignes = controlee.lignes
        colonnes = controlee.colonnes_donnees
        ecrire_table(dossier_sortie, "propre", nom, lignes.loc[lignes.statut == PROPRE, colonnes])
        isolees = lignes[lignes.statut == ISOLE]
        if len(isolees):
            ecrire_table(dossier_sortie, "isoles", nom, isolees[colonnes + colonnes_quarantaine])
        rejetees = lignes[lignes.statut == REJETE]
        if len(rejetees):
            ecrire_table(dossier_sortie, "quarantaine", nom, rejetees[colonnes + colonnes_quarantaine])
        toutes_corrections += controlee.corrections
    corrections = pd.concat(toutes_corrections, ignore_index=True) if toutes_corrections else pd.DataFrame(
        columns=["table", "fichier_source", "numero_ligne_source", "colonne", "valeur_avant", "valeur_apres", "regle",
                 "ligne_source"])
    corrections.to_csv(dossier_sortie / "corrections.csv", sep=";", index=False, encoding="utf-8")

    resume_par_table, resume_par_regle = resumer(tables_controlees, corrections)
    resume_par_table.to_csv(dossier_sortie / "resume_par_table.csv", sep=";", index=False, encoding="utf-8")
    resume_par_regle.to_csv(dossier_sortie / "resume_par_regle.csv", sep=";", index=False, encoding="utf-8")
    ecrire_rapport_html(dossier_sortie / "rapport_qualite.html", resume_par_table, resume_par_regle, tables_controlees,
                        corrections, date_extraction)

    # Les fichiers source ne doivent pas avoir changé.
    if empreintes_des_fichiers(dossier_source) != empreintes_avant:
        raise RuntimeError("les fichiers source ont changé pendant le contrôle")
    manifeste = {
        "dossier_source": str(dossier_source),
        "date_extraction": date_extraction.isoformat(),
        "duree_secondes": round(time.time() - heure_depart, 1),
        "lignes_lues": int(resume_par_table.lignes_lues.sum()),
        "lignes_propres": int(resume_par_table.lignes_propres.sum()),
        "lignes_isolees": int(resume_par_table.lignes_isolees.sum()),
        "lignes_rejetees": int(resume_par_table.lignes_rejetees.sum()),
        "valeurs_corrigees": int(len(corrections)),
        "empreintes_source_sha256": empreintes_avant,
    }
    (dossier_sortie / "manifeste.json").write_text(json.dumps(manifeste, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifeste

