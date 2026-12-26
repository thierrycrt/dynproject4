"""Tests des outils communs autour des tableaux Polars : lecture, CSV pour Excel, affichage dans le terminal."""
from __future__ import annotations

import datetime as dt

import duckdb
import polars as pl

from affichage import tableaux


def test_les_sommes_deviennent_des_nombres_ordinaires():
    """DuckDB rend les sommes en « Decimal » : sans conversion, le JSON et les graphiques ne les acceptent pas."""
    with duckdb.connect() as connexion:
        tableau = tableaux.lire(connexion, """
            SELECT SUM(quantite) AS total, CAST(12.50 AS DECIMAL(10, 2)) AS prix, DATE '2025-01-06' AS semaine
            FROM (VALUES (1), (2)) AS lignes(quantite)""")
    assert tableau.schema == {"total": pl.Float64, "prix": pl.Float64, "semaine": pl.Date}
    assert tableau.row(0) == (3.0, 12.5, dt.date(2025, 1, 6))


def test_un_parametre_n_est_jamais_execute():
    texte_piege = "x'; DROP TABLE produits; --"
    with duckdb.connect() as connexion:
        connexion.execute("CREATE TABLE produits AS SELECT 'crème' AS libelle")
        assert tableaux.lire(connexion, "SELECT * FROM produits WHERE libelle = ?", [texte_piege]).is_empty()
        assert len(tableaux.lire(connexion, "SELECT * FROM produits")) == 1


def test_csv_pour_excel():
    """BOM, point-virgule, virgule décimale, case vide, et guillemets autour d'un texte qui contient « ; »."""
    tableau = tableaux.tableau_de_lignes([{"libelle": "Crème ; jour", "prix": 12.5, "stock": 3},
                                          {"libelle": "Gel", "prix": None, "stock": 0}])
    contenu = tableaux.csv_pour_excel(tableau)
    assert contenu.startswith(b"\xef\xbb\xbf")
    assert contenu.decode("utf-8-sig").splitlines() == ["libelle;prix;stock", '"Crème ; jour";12,5;3', "Gel;;0"]


def test_type_devine_sur_toutes_les_lignes():
    """Une colonne vide au début, puis remplie très loin, garde ses valeurs."""
    lignes = [{"ecart": None}] * 500 + [{"ecart": 1.5}]
    assert tableaux.tableau_de_lignes(lignes)["ecart"][-1] == 1.5


def test_affichage_complet_dans_le_terminal(capsys):
    """Toutes les lignes sont affichées, avec des caractères acceptés par le terminal de Windows."""
    tableaux.afficher_en_entier(pl.DataFrame({"code_produit": [f"PR{numero:05}" for numero in range(60)]}))
    texte = capsys.readouterr().out
    assert "PR00000" in texte and "PR00030" in texte and "PR00059" in texte
    assert texte.isascii()
