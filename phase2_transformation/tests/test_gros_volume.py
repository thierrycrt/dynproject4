"""Tests du traitement par lots et sur plusieurs processus : les résultats ne doivent pas en dépendre."""
from __future__ import annotations

import duckdb
import pandas as pd
import pytest

from conftest import sans_message
from transformation import calcul_par_pharmacie, execution

# Définition directe des témoins : on lit les ventes de chaque pharmacie témoin de chaque diffusion.
# Trop long sur 2 000 pharmacies, mais simple à relire : sert de référence au calcul rapide du fichier 05.
REQUETE_TEMOINS_DIRECTE = """
    WITH effets AS (
        SELECT code_diffusion, code_pharmacie, code_produit, date_debut, date_fin,
               date_debut - INTERVAL 28 DAY AS debut_avant
        FROM analyse_effet_mises_en_avant
    ),
    temoins AS (
        SELECT effets.*, assortiment.code_pharmacie AS code_temoin
        FROM effets
        JOIN dim_assortiment AS assortiment ON assortiment.code_produit = effets.code_produit
                                           AND assortiment.code_pharmacie <> effets.code_pharmacie
        JOIN dim_pharmacie AS pharmacies ON pharmacies.code_pharmacie = assortiment.code_pharmacie
        WHERE NOT pharmacies.est_pharmacie_test
          AND NOT EXISTS (SELECT 1 FROM fait_diffusions AS autre
                          WHERE autre.code_pharmacie = assortiment.code_pharmacie
                            AND autre.code_produit = effets.code_produit
                            AND autre.date_debut <= effets.date_fin
                            AND autre.date_fin + INTERVAL 7 DAY >= effets.debut_avant)
    )
    SELECT temoins.code_diffusion,
           COUNT(DISTINCT temoins.code_temoin) AS nombre_temoins,
           COALESCE(SUM(ventes.quantite_vendue) FILTER (WHERE ventes.date_vente <  temoins.date_debut), 0) AS avant,
           COALESCE(SUM(ventes.quantite_vendue) FILTER (WHERE ventes.date_vente >= temoins.date_debut), 0) AS pendant
    FROM temoins
    LEFT JOIN fait_ventes_jour AS ventes
           ON ventes.code_pharmacie = temoins.code_temoin AND ventes.code_produit = temoins.code_produit
          AND ventes.date_vente BETWEEN temoins.debut_avant AND temoins.date_fin
    GROUP BY temoins.code_diffusion
"""


def lire_tables(base, noms_tables) -> dict[str, pd.DataFrame]:
    """Le contenu des tables, lignes triées, montants arrondis (l'ordre des additions change la 12e décimale)."""
    connexion = duckdb.connect(str(base), read_only=True)
    try:
        tables = {nom: connexion.execute(f"SELECT * FROM {nom} ORDER BY ALL").df() for nom in noms_tables}
        return {nom: table.round({colonne: 6 for colonne in table.select_dtypes("float").columns})
                for nom, table in tables.items()}
    finally:
        connexion.close()


def test_temoins_identiques_au_calcul_direct(requete):
    directs = {code: tuple(valeurs) for code, *valeurs in requete(REQUETE_TEMOINS_DIRECTE)}
    calcules = requete("SELECT code_diffusion, nombre_pharmacies_temoins, temoins_avant, temoins_pendant "
                       "FROM analyse_effet_mises_en_avant")
    assert len(calcules) > 0 and len(directs) > 0
    for code_diffusion, *valeurs in calcules:
        # Une diffusion sans témoin est absente du calcul direct.
        assert tuple(valeurs) == directs.get(code_diffusion, (0, None, None)), code_diffusion


def test_les_lots_ne_changent_pas_les_ventes(chaine, tmp_path, monkeypatch):
    """Un lot par pharmacie ou un seul lot pour toutes : mêmes tables."""
    tables = ["fait_lignes_ventes", "fait_ventes_jour", "fait_ventes_stock_semaine"]
    contenus = []
    for pharmacies_par_lot in (1, 1000):
        monkeypatch.setattr(execution, "PHARMACIES_PAR_LOT", pharmacies_par_lot)
        base = tmp_path / f"lots_{pharmacies_par_lot}.duckdb"
        execution.charger_et_transformer(chaine["controle"] / "propre", base, sans_message, memoire_max_go=1)
        contenus.append(lire_tables(base, tables))
    for nom_table in tables:
        assert len(contenus[0][nom_table]) > 0
        pd.testing.assert_frame_equal(contenus[0][nom_table], contenus[1][nom_table])


def test_le_nombre_de_processus_ne_change_pas_les_resultats(chaine, tmp_path):
    base = tmp_path / "travail.duckdb"
    execution.charger_et_transformer(chaine["controle"] / "propre", base, sans_message)
    noms_tables = [nom for _, module in calcul_par_pharmacie.ETAPES_PYTHON for nom in module.TABLES_PRODUITES]
    contenus = []
    for processus in (1, 3):
        resultats = tmp_path / f"resultats_{processus}.duckdb"
        calcul_par_pharmacie.calculer_toutes_les_pharmacies(base, resultats, tmp_path / "surplus", processus,
                                                            sans_message)
        contenus.append(lire_tables(resultats, noms_tables))
    for nom_table in noms_tables:
        assert len(contenus[0][nom_table]) > 0
        pd.testing.assert_frame_equal(contenus[0][nom_table], contenus[1][nom_table])


def test_chaque_fichier_par_lot_se_limite_au_lot():
    fichiers = [fichier for fichier in execution.fichiers_sql() if fichier.name.endswith(execution.FIN_DU_NOM_PAR_LOT)]
    assert len(fichiers) == 2
    for fichier in fichiers:
        assert "lot_de_pharmacies" in fichier.read_text(encoding="utf-8")


@pytest.mark.parametrize("demande, pharmacies, attendu", [(4, 100, 4), (4, 2, 2), (1, 100, 1), (3, 0, 1)])
def test_nombre_de_processus(demande, pharmacies, attendu):
    assert calcul_par_pharmacie.nombre_de_processus(demande, pharmacies) == attendu


def test_csv_ecrit_par_morceaux(tmp_path, monkeypatch):
    """Un seul en-tête, toutes les lignes, et des entiers écrits sans décimale même à côté d'une case vide."""
    monkeypatch.setattr(execution, "BLOCS_PAR_MORCEAU_CSV", 1)
    connexion = duckdb.connect()
    connexion.execute("""
        CREATE TABLE analyse_essai AS
        SELECT CAST(numero AS INTEGER) AS numero,
               CASE WHEN numero <> 9000 THEN CAST(numero AS INTEGER) END AS entier_avec_vide,
               numero / 4 AS decimal, 'texte ; é' AS texte, DATE '2025-01-06' AS jour, numero % 2 = 0 AS pair
        FROM range(10000) AS serie(numero)""")
    execution.ecrire_csv(connexion, "analyse_essai", tmp_path / "morceaux.csv")
    lignes = (tmp_path / "morceaux.csv").read_text(encoding="utf-8").splitlines()
    assert len(lignes) == 10001 and lignes[0] == "numero;entier_avec_vide;decimal;texte;jour;pair"
    assert lignes[1] == '0;0;0,0;"texte ; é";2025-01-06;True'
    assert lignes[9001] == '9000;;2250,0;"texte ; é";2025-01-06;True'
    connexion.close()


def test_csv_d_une_table_vide(tmp_path):
    connexion = duckdb.connect()
    connexion.execute("CREATE TABLE analyse_vide (code_produit VARCHAR, quantite INTEGER)")
    execution.ecrire_csv(connexion, "analyse_vide", tmp_path / "vide.csv")
    assert (tmp_path / "vide.csv").read_text(encoding="utf-8").strip() == "code_produit;quantite"
    connexion.close()
