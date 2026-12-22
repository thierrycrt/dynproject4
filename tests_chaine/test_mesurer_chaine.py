"""Tests de mesurer_chaine.py (racine du projet) sur un petit jeu d'essai déjà fait.

Lancement : python -m pytest tests_chaine
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

DOSSIER_PROJET = Path(__file__).resolve().parents[1]
for dossier in (DOSSIER_PROJET, DOSSIER_PROJET / "donnees_essai"):
    if str(dossier) not in sys.path:
        sys.path.insert(0, str(dossier))

import mesurer_chaine  # noqa: E402
from donnees_essai import installer_jeu  # noqa: E402

DATE_EXTRACTION = "2026-01-15"


def lire_resultats(fichier: Path) -> list[dict]:
    with open(fichier, encoding="utf-8", newline="") as lecture:
        return list(csv.DictReader(lecture, delimiter=";"))


@pytest.fixture(scope="module", autouse=True)
def programme_principal_propre():
    """Chaque phase est lancée dans un Python neuf, qui relit le programme principal (__main__).

    Le test du tableau de bord Streamlit, lancé avant, peut laisser son script comme programme principal :
    le Python neuf ouvrirait alors le tableau de bord. Pendant ces tests, le programme principal est mesurer_chaine.
    """
    with pytest.MonkeyPatch.context() as modification:
        modification.setitem(sys.modules, "__main__", mesurer_chaine)
        yield


@pytest.fixture(scope="module")
def mesure_complete(tmp_path_factory, programme_principal_propre):
    """Mesure les 3 phases sur un petit jeu (2 pharmacies + test, 6 mois), une seule fois pour ces tests."""
    dossier = tmp_path_factory.mktemp("mesure")
    installer_jeu("api_petite_chaine", dossier / "data" / "brut")
    fichier_resultats = dossier / "mesures.csv"
    code_retour = mesurer_chaine.main(["--donnees", str(dossier / "data"), "--etiquette", "essai",
                                       "--resultats", str(fichier_resultats), "--date-extraction", DATE_EXTRACTION])
    return code_retour, fichier_resultats


def test_mesure_des_trois_phases(mesure_complete):
    code_retour, fichier_resultats = mesure_complete
    assert code_retour == 0
    lignes = lire_resultats(fichier_resultats)
    assert [ligne["numero_phase"] for ligne in lignes] == ["1", "2", "3"]
    assert all(ligne["reussite"] == "True" for ligne in lignes)
    assert all(float(ligne["duree_secondes"]) > 0 for ligne in lignes)
    assert all(int(ligne["ram_maximum_mo"]) > 0 for ligne in lignes)


def test_description_du_jeu_et_de_la_machine(mesure_complete):
    _code_retour, fichier_resultats = mesure_complete
    ligne = lire_resultats(fichier_resultats)[0]
    assert ligne["etiquette"] == "essai"
    assert int(ligne["nombre_pharmacies"]) == 3          # 2 pharmacies + la pharmacie test
    assert int(ligne["nombre_coeurs"]) >= 1
    assert list(ligne.keys()) == mesurer_chaine.COLONNES_RESULTATS


def test_une_nouvelle_mesure_s_ajoute_a_la_fin(tmp_path, mesure_complete):
    """Une 2e mesure (phase 3 seule) ajoute une ligne, sans répéter l'en-tête."""
    _code_retour, fichier_resultats = mesure_complete
    dossier_donnees = fichier_resultats.parent / "data"
    nombre_avant = len(lire_resultats(fichier_resultats))
    assert mesurer_chaine.main(["--donnees", str(dossier_donnees), "--etiquette", "essai-2", "--depuis", "3",
                                "--resultats", str(fichier_resultats)]) == 0
    lignes = lire_resultats(fichier_resultats)
    assert len(lignes) == nombre_avant + 1
    assert lignes[-1]["etiquette"] == "essai-2"
    assert lignes[-1]["numero_phase"] == "3"


def test_phase_en_echec_arrete_la_mesure(tmp_path):
    """La phase 1 échoue sur un dossier brut vide : une seule ligne, en échec, et code retour 1."""
    (tmp_path / "data" / "brut").mkdir(parents=True)
    fichier_resultats = tmp_path / "mesures.csv"
    code_retour = mesurer_chaine.main(["--donnees", str(tmp_path / "data"), "--etiquette", "echec",
                                       "--resultats", str(fichier_resultats), "--date-extraction", DATE_EXTRACTION])
    assert code_retour == 1
    lignes = lire_resultats(fichier_resultats)
    assert len(lignes) == 1
    assert lignes[0]["reussite"] == "False"


def test_refuse_sans_dossier_brut(tmp_path):
    fichier_resultats = tmp_path / "mesures.csv"
    assert mesurer_chaine.main(["--donnees", str(tmp_path), "--etiquette", "essai",
                                "--resultats", str(fichier_resultats)]) == 1
    assert not fichier_resultats.exists()


@pytest.mark.parametrize("resultats, etiquette", [("mesures.txt", "essai"), ("mesures.csv", "../essai"),
                                                  ("mesures.csv", "essai;autre")])
def test_refuse_options_dangereuses(tmp_path, resultats, etiquette):
    (tmp_path / "data" / "brut").mkdir(parents=True)
    assert mesurer_chaine.main(["--donnees", str(tmp_path / "data"), "--etiquette", etiquette,
                                "--resultats", str(tmp_path / resultats)]) == 1
    assert not (tmp_path / resultats).exists()
