"""Tests de la phase 1 sur des jeux construits par la phase 0."""
from __future__ import annotations

import hashlib
import json
import shutil

import polars as pl
import pytest

import evaluer_controles
from conftest import DATE_EXTRACTION, lire_csv_en_texte, lire_propre, sans_message
from controle import orchestration
from controle.orchestration import empreintes_des_fichiers, executer_phase1
from controle.schemas import TABLES, TABLES_PAR_NOM
from controle.traitement import lister_fichiers


# --- Jeu propre : rien ne doit être arrêté ---------------------------------------
def test_jeu_propre_aucune_alerte(controle_propre):
    manifeste = json.loads((controle_propre / "manifeste.json").read_text(encoding="utf-8"))
    assert manifeste["lignes_rejetees"] == 0
    assert manifeste["lignes_isolees"] == 0
    assert manifeste["valeurs_corrigees"] == 0
    assert not (controle_propre / "quarantaine").exists()


def test_jeu_propre_toutes_les_lignes_gardees(jeu_propre, controle_propre):
    for table in TABLES:
        lignes_source = sum(len(lire_csv_en_texte(fichier)) for fichier in jeu_propre.glob(table.motif_fichiers))
        lignes_propres = len(lire_propre(controle_propre, table.nom))
        assert lignes_source == lignes_propres, table.nom


def test_donnees_propres_sans_colonnes_de_suivi(controle_propre):
    lignes = lire_propre(controle_propre, "lignes_tickets")
    assert list(lignes.columns) == list(next(table for table in TABLES if table.nom == "lignes_tickets").colonnes)


# --- Jeu avec erreurs : chaque erreur est bien traitée, sans fausse alerte -------
def test_toutes_les_erreurs_bien_traitees(jeu_avec_erreurs, controle_erreurs):
    par_type, fausses_alertes = evaluer_controles.evaluer(jeu_avec_erreurs, controle_erreurs)
    mal_traitees = par_type.filter(pl.col("bien_traitees") != pl.col("nombre"))
    assert mal_traitees.is_empty(), mal_traitees.rows()
    assert fausses_alertes.is_empty(), fausses_alertes.rows()


def test_aucune_ligne_perdue(jeu_avec_erreurs, controle_erreurs):
    """Chaque ligne lue se retrouve dans propre, isoles ou quarantaine."""
    for table in TABLES:
        lues = sum(len(lire_csv_en_texte(fichier)) for fichier in jeu_avec_erreurs.glob(table.motif_fichiers))
        ecrites = len(lire_propre(controle_erreurs, table.nom))
        for sous_dossier in ("isoles", "quarantaine"):
            chemin = controle_erreurs / sous_dossier / f"{table.nom}.csv"
            ecrites += len(lire_csv_en_texte(chemin)) if chemin.exists() else 0
        assert lues == ecrites, table.nom


def test_quarantaine_explique_chaque_ligne(controle_erreurs):
    for fichier in (controle_erreurs / "quarantaine").glob("*.csv"):
        quarantaine = lire_csv_en_texte(fichier)
        assert (quarantaine["regle"] != "").all()
        assert (quarantaine["fichier_source"] != "").all()
        assert quarantaine["numero_ligne_source"].cast(pl.Int64).min() >= 2


def test_rapport_et_resumes(controle_erreurs):
    page = (controle_erreurs / "rapport_qualite.html").read_text(encoding="utf-8")
    assert "Rapport qualité" in page and "DOUBLON_EXACT" in page
    assert "<script" not in page
    resume = lire_csv_en_texte(controle_erreurs / "resume_par_table.csv")
    assert set(resume["table"]) == {table.nom for table in TABLES}


# --- La source n'est jamais modifiée, et la vérité terrain n'est jamais lue -----
def test_source_non_modifiee(jeu_avec_erreurs, tmp_path):
    avant = empreintes_des_fichiers(jeu_avec_erreurs)
    executer_phase1(jeu_avec_erreurs, tmp_path / "sortie", DATE_EXTRACTION, afficher=sans_message)
    assert empreintes_des_fichiers(jeu_avec_erreurs) == avant


def test_fichiers_de_travail_effaces(controle_erreurs):
    assert not (controle_erreurs / "en_cours").exists()


def test_empreinte_par_morceaux(tmp_path, monkeypatch):
    """L'empreinte calculée par morceaux est la même que sur le fichier entier."""
    fichier = tmp_path / "fichier.csv"
    fichier.write_bytes(b"0123456789" * 1000)
    monkeypatch.setattr(orchestration, "TAILLE_MORCEAU_OCTETS", 7)
    assert orchestration.empreinte_du_fichier(fichier) == hashlib.sha256(fichier.read_bytes()).hexdigest()


def test_source_modifiee_pendant_le_controle(jeu_propre, tmp_path, monkeypatch):
    """Si un fichier source change pendant le contrôle, la phase 1 s'arrête avec une erreur."""
    empreintes_successives = iter([{"tickets.csv": "avant"}, {"tickets.csv": "après"}])
    monkeypatch.setattr(orchestration, "empreintes_des_fichiers", lambda dossier: next(empreintes_successives))
    with pytest.raises(RuntimeError, match="ont changé"):
        executer_phase1(jeu_propre, tmp_path / "sortie", DATE_EXTRACTION, afficher=sans_message)
    assert not (tmp_path / "sortie" / "manifeste.json").exists()


def test_deux_fichiers_pour_le_meme_mois_refuses(tmp_path):
    (tmp_path / "ventes").mkdir()
    for nom in ("tickets_2025-01.csv", "tickets_copie_2025-01.csv"):
        (tmp_path / "ventes" / nom).write_text("code_ticket\n", encoding="utf-8")
    with pytest.raises(ValueError, match="un seul fichier par mois"):
        lister_fichiers(tmp_path, TABLES_PAR_NOM["tickets"])


def test_resultat_identique_sans_verite_terrain(jeu_avec_erreurs, controle_erreurs, tmp_path):
    copie = tmp_path / "source_sans_verite"
    shutil.copytree(jeu_avec_erreurs, copie, ignore=shutil.ignore_patterns("_verite_terrain"))
    sortie = tmp_path / "sortie"
    executer_phase1(copie, sortie, DATE_EXTRACTION, afficher=sans_message)
    assert (sortie / "corrections.csv").read_bytes() == (controle_erreurs / "corrections.csv").read_bytes()
    for table in TABLES:
        assert lire_propre(controle_erreurs, table.nom).equals(lire_propre(sortie, table.nom)), table.nom


def test_texte_dangereux_echappe_dans_le_rapport(jeu_propre, tmp_path):
    """Un libellé contenant du HTML ne doit pas s'exécuter dans le rapport."""
    copie = tmp_path / "source"
    shutil.copytree(jeu_propre, copie)
    produits = copie / "referentiels" / "produits.csv"
    lignes = produits.read_text(encoding="utf-8").splitlines()
    valeurs = lignes[1].split(";")
    valeurs[0] = "PARA7777"
    valeurs[1] = ""                                           # EAN vide : la ligne sera rejetée
    valeurs[5] = "<script>alert(1)</script>"
    lignes.append(";".join(valeurs))
    produits.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    executer_phase1(copie, tmp_path / "sortie", DATE_EXTRACTION, afficher=sans_message)
    page = (tmp_path / "sortie" / "rapport_qualite.html").read_text(encoding="utf-8")
    assert "<script>" not in page
    assert "&lt;script&gt;" in page
