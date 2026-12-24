"""Tests des outils SQL : corrections, formats et clé EAN."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from controle.base_de_travail import FICHIER_OUTILS_SQL, chemin_sql, nom_sql, ouvrir_base_de_travail, texte_sql
from controle.schemas import TABLES


@pytest.fixture(scope="module")
def calculer():
    """Calcule une expression SQL sur une valeur."""
    connexion = duckdb.connect()
    connexion.execute(FICHIER_OUTILS_SQL.read_text(encoding="utf-8"))
    yield lambda outil, valeur: connexion.execute(f"SELECT {outil}(?)", [valeur]).fetchall()[0][0]
    connexion.close()


@pytest.mark.parametrize("outil, valeur, attendu", [
    ("sans_espaces_autour", "  PH0001\t", "PH0001"),
    ("sans_espaces_autour", "\u00a0PH0001\u00a0", "PH0001"),
    ("sans_espaces_autour", "PH0001", "PH0001"),
    ("sans_espaces_autour", "   ", ""),
    ("sans_espaces_en_trop", "  Soins   visage ", "Soins visage"),
    ("avec_virgule_decimale", "12.5", "12,5"),
    ("avec_virgule_decimale", "1.2.3", "1.2.3"),
    ("cle_de_comparaison", "  Soins   VISAGE ", "soins visage"),
    ("cle_de_comparaison", "AVÈNE", "avene"),
    ("en_nombre", "12,5", 12.5),
    ("en_nombre", "deux", None),
])
def test_corrections(calculer, outil, valeur, attendu):
    assert calculer(outil, valeur) == attendu


@pytest.mark.parametrize("code, attendu", [
    ("4006381333931", True), ("4006381333932", False), ("400638133393", False), ("40063813339a1", False),
])
def test_ean13(calculer, code, attendu):
    assert calculer("cle_ean13_juste", code) is attendu


@pytest.mark.parametrize("valeur, type_colonne, attendu", [
    ("PARA0001", "code", True), ("para0001", "code", False), ("12", "entier", True), ("deux", "entier", False),
    ("-3", "entier", True), ("12,5", "decimal", True), ("12.5", "decimal", False), ("2025-02-28", "date", True),
    ("2025-02-30", "date", False), ("25/02/2025", "date", False), ("09:05", "heure", True), ("25:00", "heure", False),
    ("True", "booleen", True), ("oui", "booleen", False), ("2900067082712", "ean", True),
])
def test_formats(calculer, valeur, type_colonne, attendu):
    assert calculer(f"est_au_format_{type_colonne}", valeur) is attendu


def test_textes_sql_proteges():
    assert texte_sql("l'été") == "'l''été'"
    assert nom_sql('a"b') == '"a""b"'


def test_unification_seulement_sur_les_petites_tables():
    """L'écriture la plus fréquente est cherchée dans un seul fichier : pas possible sur une table mensuelle."""
    for table in TABLES:
        assert not (table.textes_a_unifier and table.date_du_fichier_mensuel), table.nom


@pytest.mark.parametrize("memoire_max_go", [None, 1])
def test_memoire_limitee(tmp_path, memoire_max_go):
    connexion = duckdb.connect()
    limite_duckdb = connexion.execute("SELECT current_setting('memory_limit')").fetchall()[0][0]
    connexion.close()
    connexion = ouvrir_base_de_travail(tmp_path, tmp_path, tmp_path / "surplus_memoire", memoire_max_go)
    limite_choisie = connexion.execute("SELECT current_setting('memory_limit')").fetchall()[0][0]
    connexion.close()
    assert limite_choisie != limite_duckdb


def test_duckdb_limite_a_ses_dossiers(tmp_path):
    """Hors de la source et de la sortie, DuckDB ne peut ni lire ni écrire. Le réglage est verrouillé."""
    source, sortie, ailleurs = tmp_path / "source", tmp_path / "sortie", tmp_path / "ailleurs"
    for dossier in (source, sortie, ailleurs):
        dossier.mkdir()
    (ailleurs / "secret.csv").write_text("colonne\nvaleur\n", encoding="utf-8")
    connexion = ouvrir_base_de_travail(source, sortie, sortie / "surplus_memoire")
    try:
        with pytest.raises(duckdb.PermissionException):
            connexion.execute(f"SELECT * FROM read_csv({chemin_sql(ailleurs / 'secret.csv')})")
        with pytest.raises(duckdb.PermissionException):
            connexion.execute(f"COPY (SELECT 1) TO {chemin_sql(ailleurs / 'ecrit.csv')}")
        with pytest.raises(duckdb.InvalidInputException):
            connexion.execute("SET enable_external_access = true")
    finally:
        connexion.close()
    assert not Path(ailleurs / "ecrit.csv").exists()
