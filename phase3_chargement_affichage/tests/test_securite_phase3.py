"""Tests de sécurité de la phase 3."""
from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pytest

import charger
from conftest import DOSSIER_PHASE3

MOTS_INTERDITS = [
    r"\beval\(", r"\bexec\(", r"(?<![\w.])compile\(", r"__import__", r"\bpickle\b", r"\bsubprocess\b",
    r"os\.system", r"os\.popen", r"\bsocket\b", r"\burllib\b", r"\brequests\b", r"base64",
    r"unsafe_allow_html", r"components\.html",
]


def test_aucun_code_dangereux():
    for fichier in DOSSIER_PHASE3.rglob("*.py"):
        if "tests" in fichier.parts:
            continue
        texte = fichier.read_text(encoding="utf-8")
        for motif in MOTS_INTERDITS:
            assert not re.search(motif, texte), f"{motif} trouvé dans {fichier.name}"


def test_aucun_fichier_cache():
    caches = [chemin for chemin in DOSSIER_PHASE3.rglob(".*")
              if "__pycache__" not in chemin.parts and ".pytest_cache" not in chemin.parts]
    assert caches == []


def test_requetes_sans_valeur_collee():
    """Dans les requêtes, une valeur choisie à l'écran passe toujours par « ? », jamais par du texte collé."""
    texte = (DOSSIER_PHASE3 / "affichage" / "requetes.py").read_text(encoding="utf-8")
    for morceau_f_string in re.findall(r'f"""(.*?)"""', texte, flags=re.DOTALL):
        # Le seul élément inséré dans une requête est le filtre commun, qui ne contient que des « ? ».
        assert set(re.findall(r"\{(\w+)\}", morceau_f_string)) <= {"FILTRE_PHARMACIES_ET_MOIS"}


def test_le_tableau_de_bord_ouvre_la_base_en_lecture_seule(chaine):
    texte = (DOSSIER_PHASE3 / "tableau_de_bord.py").read_text(encoding="utf-8")
    assert "read_only=True" in texte
    connexion = duckdb.connect(str(chaine["base"]), read_only=True)
    with pytest.raises(duckdb.Error):
        connexion.sql("DELETE FROM dim_produit")
    connexion.close()


def test_refuse_de_remplacer_sans_option(chaine):
    with pytest.raises(SystemExit):
        charger.verifier_chemins(chaine["entrepot"], chaine["base"], remplacer=False)


def test_refuse_une_memoire_nulle(chaine, tmp_path):
    with pytest.raises(SystemExit):
        charger.main(["--entrepot", str(chaine["entrepot"]), "--base", str(tmp_path / "base.duckdb"),
                      "--memoire-max-go", "0"])
    assert not (tmp_path / "base.duckdb").exists()


def test_refuse_un_fichier_qui_n_est_pas_une_base(chaine, tmp_path):
    with pytest.raises(SystemExit):
        charger.verifier_chemins(chaine["entrepot"], tmp_path / "rapport.txt", remplacer=True)


def test_refuse_une_base_dans_l_entrepot(chaine):
    with pytest.raises(SystemExit):
        charger.verifier_chemins(chaine["entrepot"], chaine["entrepot"] / "base.duckdb", remplacer=True)


def test_refuse_un_dossier_qui_n_est_pas_la_phase2(tmp_path):
    with pytest.raises(SystemExit):
        charger.verifier_chemins(tmp_path, tmp_path.parent / "base.duckdb", remplacer=False)


def test_ecoute_seulement_l_ordinateur_local():
    """La commande documentée limite le tableau de bord à l'ordinateur local."""
    for nom in ("README.md", "charger.py"):
        assert "--server.address 127.0.0.1" in (DOSSIER_PHASE3 / nom).read_text(encoding="utf-8")
    assert Path(DOSSIER_PHASE3 / "Dockerfile").is_file()
