"""Tests des analyses reprises de la V2 : semaines, référence sans mise en avant, prévision, risque de rupture."""
from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from transformation import prevision, reference_mises_en_avant, risque_rupture

SEMAINE = dt.timedelta(weeks=1)


def semaines_a_partir_de(premier_lundi: dt.date, nombre: int) -> list[dt.date]:
    """Les lundis de semaines qui se suivent."""
    return [premier_lundi + rang * SEMAINE for rang in range(nombre)]


# ---------------- ventes et stock par semaine (07_semaines.sql et 07_semaines_par_lot.sql) ----------------
def test_une_ligne_par_produit_et_par_semaine(requete):
    (lignes, produits, semaines), = requete(
        "SELECT COUNT(*), COUNT(DISTINCT code_pharmacie || code_produit), COUNT(DISTINCT semaine) "
        "FROM fait_ventes_stock_semaine")
    assert lignes == produits * semaines
    assert requete("SELECT COUNT(*) FROM fait_ventes_stock_semaine WHERE ISODOW(semaine) <> 1")[0][0] == 0


def test_ventes_et_manquants_des_semaines_completes(requete):
    (vendues, perdues), = requete("SELECT SUM(quantite_vendue), SUM(ventes_perdues) FROM fait_ventes_stock_semaine")
    fin = "(SELECT MAX(semaine) + INTERVAL 6 DAY FROM fait_ventes_stock_semaine)"
    assert vendues == requete(f"SELECT SUM(quantite) FROM fait_lignes_ventes WHERE date_vente <= {fin}")[0][0]
    assert perdues == requete(f"SELECT SUM(quantite_non_servie) FROM fait_manquants WHERE date_manquant <= {fin}")[0][0]
    assert requete("SELECT COUNT(*) FROM fait_ventes_stock_semaine "
                   "WHERE demande <> quantite_vendue + ventes_perdues OR est_en_rupture <> (ventes_perdues > 0)")[0][0] == 0


def test_stock_recalcule_egal_aux_inventaires(requete):
    """Fin de mois un samedi ou un dimanche : le stock de fin de semaine doit être celui de l'inventaire.

    Le jeu d'essai contient des erreurs injectées : la phase 1 écarte quelques lignes (ventes, réceptions).
    On accepte donc moins de 1 % d'écarts. Sur un jeu sans erreur, l'égalité est exacte.
    """
    (comparees, ecarts), = requete("""
        SELECT COUNT(*), COUNT(*) FILTER (WHERE semaines.stock_fin <> inventaires.quantite_en_stock)
        FROM fait_stock_fin_de_mois AS inventaires
        JOIN fait_ventes_stock_semaine AS semaines
          ON semaines.code_pharmacie = inventaires.code_pharmacie AND semaines.code_produit = inventaires.code_produit
         AND semaines.semaine = DATE_TRUNC('week', inventaires.date_inventaire)
        WHERE ISODOW(inventaires.date_inventaire) IN (6, 7)""")
    assert comparees > 0 and ecarts / comparees < 0.01
    (negatives, lignes), = requete("SELECT COUNT(*) FILTER (WHERE stock_fin < 0 OR en_cours_fournisseur < 0), COUNT(*) "
                                   "FROM fait_ventes_stock_semaine")
    assert negatives / lignes < 0.01


def test_diffusions_par_semaine(requete):
    (lignes_attendues,), = requete("SELECT SUM(nombre_semaines) FROM fait_diffusions")
    (lignes,), = requete("SELECT COUNT(*) FROM fait_diffusions_semaine")
    assert 0 < lignes <= lignes_attendues                   # les semaines après la fin des données sont écartées


# ---------------- référence sans mise en avant ----------------
def test_blocs_consecutifs():
    lundi = dt.date(2025, 3, 3)
    semaines = [lundi, lundi + SEMAINE, lundi + 4 * SEMAINE]
    assert reference_mises_en_avant.blocs_consecutifs(semaines) == [[lundi, lundi + SEMAINE], [lundi + 4 * SEMAINE]]


def test_reference_d_un_bloc_calculee_a_la_main():
    """Demande de 10 il y a un an, 20 cette année : niveau x2, donc référence = 10 x 2 = 20."""
    semaines = semaines_a_partir_de(dt.date(2024, 1, 1), 80)
    demande = dict(zip(semaines, [10.0] * 52 + [20.0] * 28))
    bloc = [semaines[70], semaines[71]]
    assert reference_mises_en_avant.reference_du_bloc(demande, bloc) == [20.0, 20.0]


def test_reference_sans_historique_moyenne_des_4_semaines():
    semaines = semaines_a_partir_de(dt.date(2025, 1, 6), 10)
    demande = dict(zip(semaines, [4.0, 8.0, 12.0, 16.0, 20.0, 24.0, 2, 2, 2, 2]))
    assert reference_mises_en_avant.reference_du_bloc(demande, [semaines[6]]) == [(12 + 16 + 20 + 24) / 4]


def test_statuts_diffusee_et_apres(requete):
    (sans_reference,), = requete("SELECT COUNT(*) FROM analyse_semaines_mises_en_avant "
                                 "WHERE statut = 'diffusee' AND reference_sans_mise_en_avant IS NULL")
    assert sans_reference == 0
    (apres_aussi_diffusee,), = requete("""
        SELECT COUNT(*) FROM analyse_semaines_mises_en_avant AS statuts
        JOIN fait_diffusions_semaine AS diffusions USING (code_pharmacie, code_produit, semaine)
        WHERE statuts.statut = 'apres'""")
    assert apres_aussi_diffusee == 0


def test_mise_en_avant_vend_plus_que_la_reference(requete):
    """L'effet réel des têtes de gondole est caché dans les ventes : la référence doit le faire ressortir."""
    (vendu, reference), = requete("""
        SELECT SUM(semaines.quantite_vendue), SUM(statuts.reference_sans_mise_en_avant)
        FROM analyse_semaines_mises_en_avant AS statuts
        JOIN fait_ventes_stock_semaine AS semaines USING (code_pharmacie, code_produit, semaine)
        WHERE statuts.statut = 'diffusee' AND NOT semaines.est_en_rupture AND code_pharmacie <> 'PH0000'""")
    assert vendu > 1.2 * reference


# ---------------- prévision ----------------
def ventes_un_produit(demande):
    semaines = semaines_a_partir_de(dt.date(2024, 1, 1), len(demande))
    return pl.DataFrame({"code_produit": "P1", "semaine": semaines, "demande": demande, "mise_en_avant": 0,
                         "categorie": "Solaire", "prix_vente_ttc": 10.0})


def test_les_variables_n_utilisent_pas_l_avenir():
    """Changer la demande APRÈS l'origine ne change aucune variable de cette origine (seulement la cible)."""
    demande = list(range(10, 130))
    origine = dt.date(2024, 1, 1) + 100 * SEMAINE
    avant = prevision.table_apprentissage(ventes_un_produit(demande))
    apres = prevision.table_apprentissage(ventes_un_produit(demande[:101] + [999] * 19))
    variables = [nom for nom in prevision.VARIABLES if nom not in ("mise_en_avant_cible", "horizon")]
    assert len(avant.filter(semaine=origine)) == 4                       # les 4 horizons
    assert_frame_equal(avant.filter(semaine=origine).select("horizon", *variables),
                       apres.filter(semaine=origine).select("horizon", *variables))


def test_la_cible_est_la_demande_h_semaines_plus_tard():
    demande = list(range(10, 130))
    table = prevision.table_apprentissage(ventes_un_produit(demande))
    ligne = table.filter(semaine=dt.date(2024, 1, 1) + 60 * SEMAINE, horizon=3).row(0, named=True)
    assert ligne["cible"] == demande[63] and ligne["demande_0"] == demande[60]
    assert ligne["moyenne_4"] == np.mean(demande[57:61])


def test_decoupage_dans_le_temps():
    table = prevision.table_apprentissage(ventes_un_produit(list(range(10, 130))))
    debut = dt.date(2024, 1, 1) + 100 * SEMAINE
    apprentissage, test = prevision.decouper(table, debut)
    assert apprentissage["semaine_cible"].max() < debut <= test["semaine_cible"].min()


def test_mesures():
    resultat = prevision.mesures(pl.Series([2.0, 4.0, 10.0]), pl.Series([2.0, 2.0, 13.0]))
    assert resultat["mae"] == pytest.approx(5 / 3)
    assert resultat["wape_pourcent"] == pytest.approx(5 / 16 * 100)
    assert resultat["biais_pourcent"] == pytest.approx(1 / 16 * 100)


def test_previsions_produites(requete):
    (pharmacies, horizons, negatives), = requete(
        "SELECT COUNT(DISTINCT code_pharmacie), COUNT(DISTINCT horizon), COUNT(*) FILTER (WHERE demande_prevue < 0) "
        "FROM analyse_prevision_ventes")
    assert pharmacies == 7 and horizons == 4 and negatives == 0
    methodes = {ligne[0] for ligne in requete("SELECT DISTINCT methode FROM analyse_prevision_evaluation")}
    assert methodes == {"modèle", "moyenne 4 semaines", "naïf (= dernière semaine)", "naïf saisonnier recalé"}


# ---------------- risque de rupture ----------------
FIABLE = {"taux_perte_apres_livraison": 0.0, "taux_perte_apres_perte": 0.9, "retards": np.array([0])}


def simuler(stock_depart, demande_jour=10.0, ecart_type=5.0, commandes=(), **options):
    demande_par_jour = np.full(risque_rupture.JOURS_SIMULES, demande_jour)
    return risque_rupture.simuler_produit(stock_depart, demande_par_jour, ecart_type, commandes, FIABLE, 2000,
                                          np.random.default_rng(0), **options)


def test_la_probabilite_ne_baisse_pas_quand_l_horizon_s_allonge():
    probas, _ = simuler(200)
    valeurs = [probas[horizon] for horizon in risque_rupture.HORIZONS]
    assert valeurs == sorted(valeurs)


def test_stock_enorme_aucun_risque():
    probas, jour_median = simuler(1_000_000)
    assert all(proba == 0 for proba in probas.values()) and np.isinf(jour_median)


def test_stock_minuscule_rupture_quasi_certaine():
    probas, jour_median = simuler(1)
    assert probas[15] > 0.99 and jour_median <= 2


def test_une_livraison_attendue_reduit_le_risque():
    commande = [(500, 10)]                      # 500 unités, attendues dans 10 jours
    sans, _ = simuler(150)
    avec, _ = simuler(150, commandes=commande)
    assert avec[30] < sans[30]


def test_une_derniere_livraison_vide_augmente_le_risque():
    """La commande attendue sera sans doute perdue elle aussi."""
    commande = [(500, 3)]
    normale, _ = simuler(60, commandes=commande)
    apres_livraison_vide, _ = simuler(60, commandes=commande, derniere_livraison_vide=True)
    assert normale[15] < 0.05 and apres_livraison_vide[15] > 0.85


def commandes_un_produit(quantites_recues: list[float | None]) -> risque_rupture.Donnees:
    """Une commande de 30 unités par semaine. None = jamais reçue."""
    semaines = semaines_a_partir_de(dt.date(2025, 1, 6), len(quantites_recues))
    commandes = pl.DataFrame({
        "numero_commande": [f"P1-{semaine:%Y%m%d}" for semaine in semaines], "code_produit": "P1",
        "code_fournisseur": "F1", "semaine_commande": semaines, "quantite_commandee": 30,
        "date_reception_prevue": [semaine + dt.timedelta(days=3) for semaine in semaines],
        "semaine_reception": semaines,
        "quantite_recue": quantites_recues})
    receptions = commandes.drop_nulls("quantite_recue").select("numero_commande", "semaine_reception", "quantite_recue")
    return risque_rupture.Donnees(ventes=pl.DataFrame(), commandes=commandes, receptions=receptions)


def test_une_reception_a_zero_est_une_commande_perdue():
    donnees = commandes_un_produit([30, 30, 0, 0, None, 30, 30, 30])
    fiabilite = risque_rupture.fiabilite_fournisseurs(donnees, dt.date(2025, 12, 1))["F1"]
    # Après une livraison : 1 perte sur 5 commandes. Après une perte : 2 pertes sur 3.
    assert fiabilite["taux_perte_apres_livraison"] == pytest.approx(1 / 5)
    assert fiabilite["taux_perte_apres_perte"] == pytest.approx(2 / 3)


def test_derniere_livraison_vide():
    assert risque_rupture.produits_a_derniere_livraison_vide(commandes_un_produit([30, 0, None])) == {"P1"}
    assert risque_rupture.produits_a_derniere_livraison_vide(commandes_un_produit([0, 30, None])) == set()


def test_pharmacie_sans_aucune_commande():
    """Pas de règle de commande connue : le calcul se fait quand même, sans nouvelle commande."""
    semaines = semaines_a_partir_de(dt.date(2025, 1, 6), 20)
    ventes = pl.DataFrame({
        "code_produit": "P1", "semaine": semaines, "numero_semaine": [semaine.isocalendar().week for semaine in semaines],
        "demande": 7, "stock_fin": 70, "en_cours_fournisseur": 0, "quantite_commandee": 0, "libelle": "Crème",
        "categorie": "Visage", "marque": "Marque", "code_fournisseur": "F1", "delai_semaines": 1, "conditionnement": 1})
    aucune_commande = commandes_un_produit([30]).commandes.clear()
    donnees = risque_rupture.Donnees(ventes=ventes, commandes=aucune_commande, receptions=aucune_commande)
    resultats, synthese = risque_rupture.calculer_risques(donnees)
    # 70 unités pour 7 par semaine : le stock tient environ 70 jours, dans les deux scénarios.
    ligne = resultats.row(0, named=True)
    assert ligne["couverture_jours"] == 70 and ligne["proba_rupture_15j"] == 0
    assert synthese["produits_simules"] == 1 and synthese["ruptures_actuelles"] == 0


def test_risques_de_la_chaine(requete):
    (probas_invalides,), = requete("""
        SELECT COUNT(*) FROM analyse_risque_rupture
        WHERE NOT (proba_rupture_15j BETWEEN 0 AND 1) OR proba_rupture_30j < proba_rupture_15j
           OR proba_rupture_60j < proba_rupture_30j OR stock_actuel <= 0""")
    assert probas_invalides == 0
    (ecarts,), = requete("""
        SELECT COUNT(*) FROM analyse_risque_rupture_synthese AS synthese
        WHERE rupture_probable_15j <> (SELECT COUNT(*) FROM analyse_risque_rupture AS risques
                                       WHERE risques.code_pharmacie = synthese.code_pharmacie
                                         AND risques.risque_15j = 'probable')""")
    assert ecarts == 0


def test_produits_deja_en_rupture_comptes_a_part(requete):
    (ecarts,), = requete("""
        SELECT COUNT(*) FROM analyse_risque_rupture_synthese AS synthese
        WHERE synthese.ruptures_actuelles + synthese.produits_simules <>
              (SELECT COUNT(*) FROM dim_assortiment WHERE dim_assortiment.code_pharmacie = synthese.code_pharmacie)""")
    assert ecarts == 0
