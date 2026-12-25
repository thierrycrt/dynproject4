"""Préparation des tests : chaîne phase 0 -> 1 -> 2 -> chargement, sur un petit jeu, faite une fois."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

DOSSIER_PHASE3 = Path(__file__).resolve().parents[1]
DOSSIER_PROJET = DOSSIER_PHASE3.parent
sys.path.insert(0, str(DOSSIER_PHASE3))
sys.path.insert(0, str(DOSSIER_PHASE3 / "scripts"))   # scripts des pages HTML
sys.path.insert(0, str(DOSSIER_PROJET / "phase2_transformation"))
sys.path.insert(0, str(DOSSIER_PROJET / "phase1_extraction_controle"))
sys.path.insert(0, str(DOSSIER_PROJET / "donnees_essai"))

from chargement.chargement import charger_base  # noqa: E402  (phase 3)
from donnees_essai import installer_jeu  # noqa: E402  (jeux d'essai déjà faits)
from controle.orchestration import executer_phase1  # noqa: E402  (phase 1)
from transformation.execution import executer_phase2  # noqa: E402  (phase 2)

# Jeu d'essai « phase3 » : 3 pharmacies + test, année 2025, avec erreurs.


def sans_message(message: str) -> None:
    """Remplace print pendant les tests."""


@pytest.fixture(autouse=True)
def programme_principal_remis_en_place():
    """Remet le programme principal de Python après chaque test.

    Pour tester le tableau de bord, Streamlit prend la place du programme principal et ne la rend pas.
    Sans cette remise en place, les processus lancés ensuite par la phase 2 ouvriraient le tableau de bord.
    """
    programme_principal = sys.modules["__main__"]
    yield
    sys.modules["__main__"] = programme_principal


@pytest.fixture(scope="session")
def chaine(tmp_path_factory) -> dict[str, Path]:
    racine = tmp_path_factory.mktemp("chaine")
    dossiers = {nom: racine / nom for nom in ("source", "controle", "entrepot")}
    dossiers["base"] = racine / "dynproject3.duckdb"
    installer_jeu("phase3", dossiers["source"])
    executer_phase1(dossiers["source"], dossiers["controle"], dt.date(2026, 1, 15), afficher=sans_message)
    executer_phase2(dossiers["controle"], dossiers["entrepot"], afficher=sans_message)
    charger_base(dossiers["entrepot"], dossiers["controle"], dossiers["base"], afficher=sans_message)
    return dossiers


@pytest.fixture(scope="session")
def chemin_base_deux_ans(tmp_path_factory) -> Path:
    """Base sur le jeu « phase2 » (2 ans) : assez de semaines pour que la phase 2 fasse la prévision (environ 40 s)."""
    racine = tmp_path_factory.mktemp("deux_ans")
    installer_jeu("phase2", racine / "source")
    executer_phase1(racine / "source", racine / "controle", dt.date(2026, 1, 15), afficher=sans_message)
    executer_phase2(racine / "controle", racine / "entrepot", afficher=sans_message)
    charger_base(racine / "entrepot", racine / "controle", racine / "base.duckdb", afficher=sans_message)
    return racine / "base.duckdb"
