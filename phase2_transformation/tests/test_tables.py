"""Tests du schéma en étoile et des analyses."""
from __future__ import annotations

import duckdb
import polars as pl
import pytest

import evaluer_effet_mises_en_avant

TABLES_ATTENDUES = {
    "dim_date", "dim_produit", "dim_pharmacie", "dim_fournisseur", "dim_emplacement",
    "fait_lignes_ventes", "fait_tickets", "fait_ventes_jour", "fait_achats", "fait_stock_fin_de_mois",
    "fait_demarque", "fait_diffusions", "fait_manquants",
    "analyse_ventes_mensuelles", "analyse_tickets_mensuels", "analyse_abc_produits", "analyse_saisonnalite_categories",
    "analyse_effet_mises_en_avant", "analyse_effet_mises_en_avant_synthese", "analyse_unites_gratuites",
    "analyse_service_fournisseurs", "analyse_stock_mensuel",
    # Analyses reprises de la V2
    "dim_assortiment", "dim_tarif_vente", "fait_ventes_stock_semaine", "fait_diffusions_semaine",
    "analyse_semaines_mises_en_avant", "analyse_prevision_ventes", "analyse_prevision_evaluation",
    "analyse_prevision_categories", "analyse_risque_rupture", "analyse_risque_rupture_synthese",
}


def lire_propre(chaine, table):
    dossier_table = chaine["controle"] / "propre" / table
    return duckdb.read_parquet(str(dossier_table / "*.parquet")).pl()


def test_toutes_les_tables_produites(chaine):
    produites = {fichier.stem for fichier in chaine["entrepot"].rglob("*.parquet")}
    assert produites == TABLES_ATTENDUES
    dictionnaire = pl.read_csv(chaine["entrepot"] / "dictionnaire_des_donnees.csv", separator=";")
    assert set(dictionnaire["table"]) == TABLES_ATTENDUES
    # Les fichiers de travail sont effacés.
    assert {element.name for element in chaine["entrepot"].iterdir()} == {
        "etoile", "analyses", "dictionnaire_des_donnees.csv", "manifeste.json"}


def test_aucune_ligne_de_vente_perdue(chaine, requete):
    nombre_propres = len(lire_propre(chaine, "lignes_tickets"))
    assert requete("SELECT COUNT(*) FROM fait_lignes_ventes")[0][0] == nombre_propres


def test_aucun_manquant_perdu(chaine, requete):
    nombre_propres = len(lire_propre(chaine, "manquants"))
    assert nombre_propres > 0
    assert requete("SELECT COUNT(*) FROM fait_manquants")[0][0] == nombre_propres


def test_chiffre_affaires_identique_partout(requete):
    total_lignes = requete("SELECT ROUND(SUM(montant_ttc), 2) FROM fait_lignes_ventes")[0][0]
    total_jour = requete("SELECT ROUND(SUM(montant_ttc), 2) FROM fait_ventes_jour")[0][0]
    total_mensuel = requete("SELECT ROUND(SUM(chiffre_affaires_ttc), 2) FROM analyse_ventes_mensuelles")[0][0]
    assert total_lignes == pytest.approx(total_jour, abs=0.05)
    assert total_lignes == pytest.approx(total_mensuel, abs=1.0)


def test_calendrier_continu_et_ferme_le_dimanche(requete):
    nombre_jours, premier, dernier = requete("SELECT COUNT(*), MIN(date_jour), MAX(date_jour) FROM dim_date")[0]
    assert nombre_jours == (dernier - premier).days + 1
    assert requete("SELECT COUNT(*) FROM dim_date WHERE jour_semaine = 7 AND est_ouvert")[0][0] == 0


def test_marge_coherente(requete):
    marge, chiffre_ht, cout = requete(
        "SELECT SUM(marge_estimee_ht), SUM(montant_ht), SUM(cout_achat_ht) FROM fait_lignes_ventes")[0]
    assert marge == pytest.approx(chiffre_ht - cout, rel=1e-4)
    assert 0.2 < marge / chiffre_ht < 0.6           # taux de marge réaliste en parapharmacie


def test_classement_abc(requete):
    resultats = requete("""
        SELECT classe_abc, MAX(part_cumulee_pourcent), COUNT(DISTINCT code_pharmacie)
        FROM analyse_abc_produits GROUP BY classe_abc ORDER BY classe_abc""")
    classes = {classe: (part_max, nombre) for classe, part_max, nombre in resultats}
    assert set(classes) == {"A", "B", "C"}
    assert classes["A"][0] <= 80 and classes["B"][0] <= 95
    # Peu de produits font l'essentiel du chiffre d'affaires.
    part_produits_a = requete("SELECT AVG(CASE WHEN classe_abc = 'A' THEN 1 ELSE 0 END) FROM analyse_abc_produits")[0][0]
    assert part_produits_a < 0.5


def test_saisonnalite_solaire(requete):
    juillet, janvier = requete("""
        SELECT MAX(indice_saisonnier) FILTER (WHERE numero_mois = 7), MAX(indice_saisonnier) FILTER (WHERE numero_mois = 1)
        FROM analyse_saisonnalite_categories WHERE categorie = 'Solaire'""")[0]
    assert juillet > 1.8 and janvier < 0.5
    moyenne = requete("SELECT AVG(indice_saisonnier) FROM analyse_saisonnalite_categories WHERE categorie = 'Bébé'")[0][0]
    assert moyenne == pytest.approx(1.0, abs=0.01)


def test_unites_gratuites_seulement_chez_les_laboratoires(requete):
    taux = dict(requete("""
        SELECT type_fournisseur, SUM(unites_gratuites_recues) FROM analyse_unites_gratuites GROUP BY type_fournisseur"""))
    assert taux["LABORATOIRE"] > 0
    assert taux.get("GROSSISTE", 0) == 0


def test_service_fournisseurs(requete):
    for taux_service, delai in requete("SELECT taux_service_pourcent, delai_moyen_jours FROM analyse_service_fournisseurs"):
        assert 50 <= taux_service <= 100
        assert 1 <= delai <= 10


def test_effet_tete_de_gondole_pharmacie_test(requete):
    """La pharmacie test a un effet exact de ×2 : l'estimation doit le retrouver."""
    effet = requete("""
        SELECT SUM(ventes_pendant) / SUM(ventes_attendues_sans_mise_en_avant)
        FROM analyse_effet_mises_en_avant WHERE code_pharmacie = 'PH0000' AND exposition = 'TETE_DE_GONDOLE'""")[0][0]
    assert effet == pytest.approx(2.0, rel=0.05)


def test_effet_estime_proche_de_la_verite(chaine):
    resultat = evaluer_effet_mises_en_avant.evaluer(chaine["source"], chaine["entrepot"])
    tetes = resultat.row(by_predicate=(pl.col("groupe") == "pharmacies réelles")
                         & (pl.col("exposition") == "TETE_DE_GONDOLE"), named=True)
    assert abs(tetes["ecart_relatif_pourcent"]) < 10
    assert tetes["effet_estime_phase2"] > 1.3
