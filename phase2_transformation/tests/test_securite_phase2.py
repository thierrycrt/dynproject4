"""Tests de sécurité de la phase 2."""
from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pytest

import transformer
from conftest import DOSSIER_PHASE2, sans_message
from transformation import execution

MOTS_INTERDITS_PYTHON = [
    r"\beval\(", r"\bexec\(", r"(?<![\w.])compile\(", r"__import__", r"\bpickle\b", r"\bsubprocess\b",
    r"os\.system", r"os\.popen", r"\bsocket\b", r"\burllib\b", r"\brequests\b", r"base64",
]
# Instructions SQL qui touchent aux fichiers ou aux extensions : interdites dans les requêtes.
MOTS_INTERDITS_SQL = [r"\bCOPY\b", r"\bATTACH\b", r"\bINSTALL\b", r"\bLOAD\b", r"\bEXPORT\b", r"read_csv",
                      r"read_parquet", r"read_text", r"read_blob", r"\bhttp", r"\bSET\b", r"\bPRAGMA\b"]


def test_aucun_code_python_dangereux():
    for fichier in DOSSIER_PHASE2.rglob("*.py"):
        if "tests" in fichier.parts:
            continue
        texte = fichier.read_text(encoding="utf-8")
        for motif in MOTS_INTERDITS_PYTHON:
            assert not re.search(motif, texte), f"{motif} trouvé dans {fichier.name}"


def test_requetes_sql_sans_acces_aux_fichiers():
    for fichier in execution.fichiers_sql():
        texte = fichier.read_text(encoding="utf-8")
        for motif in MOTS_INTERDITS_SQL:
            assert not re.search(motif, texte, flags=re.IGNORECASE), f"{motif} trouvé dans {fichier.name}"


def test_aucun_fichier_cache():
    caches = [chemin for chemin in DOSSIER_PHASE2.rglob(".*")
              if "__pycache__" not in chemin.parts and ".pytest_cache" not in chemin.parts]
    assert caches == []


def test_la_phase2_ne_lit_pas_la_verite_terrain():
    for fichier in list((DOSSIER_PHASE2 / "transformation").glob("*.py")) + execution.fichiers_sql():
        texte = fichier.read_text(encoding="utf-8")
        assert "_verite_terrain" not in texte, fichier.name


def test_une_requete_ne_peut_pas_lire_un_fichier(chaine, tmp_path, monkeypatch):
    """Même si quelqu'un ajoute une requête qui lit un fichier, DuckDB la bloque."""
    requete_piege = tmp_path / "99_piege.sql"
    requete_piege.write_text("CREATE TABLE fuite AS SELECT * FROM read_text('/etc/hostname');", encoding="utf-8")
    monkeypatch.setattr(execution, "fichiers_sql", lambda: [requete_piege])
    with pytest.raises(duckdb.PermissionException):
        execution.charger_et_transformer(chaine["controle"] / "propre", tmp_path / "travail.duckdb", sans_message)


def test_une_requete_ne_peut_pas_changer_les_reglages(chaine, tmp_path, monkeypatch):
    """Les réglages de sécurité sont verrouillés avant les requêtes."""
    requete_piege = tmp_path / "99_piege.sql"
    requete_piege.write_text("SET allowed_directories = ['/'];", encoding="utf-8")
    monkeypatch.setattr(execution, "fichiers_sql", lambda: [requete_piege])
    with pytest.raises(duckdb.Error):
        execution.charger_et_transformer(chaine["controle"] / "propre", tmp_path / "travail.duckdb", sans_message)


@pytest.mark.parametrize("option", ["--memoire-max-go", "--processus"])
def test_refuse_une_option_nulle(chaine, tmp_path, option):
    with pytest.raises(SystemExit):
        transformer.main(["--controle", str(chaine["controle"]), "--sortie", str(tmp_path / "sortie"), option, "0"])
    assert not (tmp_path / "sortie").exists()


def test_refuse_une_sortie_dans_le_dossier_de_la_phase1(chaine):
    with pytest.raises(SystemExit):
        transformer.verifier_dossiers(chaine["controle"], chaine["controle"] / "entrepot", remplacer=False)


def test_refuse_un_dossier_sans_phase1(tmp_path):
    with pytest.raises(SystemExit):
        transformer.verifier_dossiers(tmp_path / "rien", tmp_path / "sortie", remplacer=False)


def test_refuse_un_dossier_non_vide_sans_temoin(chaine, tmp_path):
    (tmp_path / "important.txt").write_text("à garder")
    with pytest.raises(SystemExit):
        transformer.verifier_dossiers(chaine["controle"], tmp_path, remplacer=True)
    assert (tmp_path / "important.txt").exists()


def test_refuse_le_dossier_personnel(chaine):
    with pytest.raises(SystemExit):
        transformer.verifier_dossiers(chaine["controle"], Path.home(), remplacer=True)
