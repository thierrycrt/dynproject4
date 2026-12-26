"""Prévision de la demande des 4 prochaines semaines, produit par produit (méthode de la V2).

Question : à la fin de la semaine t, combien chaque produit sera-t-il demandé en t+1, t+2, t+3, t+4 ?

Vocabulaire :
  origine = la semaine t où l'on fait la prévision (on connaît tout jusqu'à t inclus, rien après) ;
  cible   = la semaine prévue, t + horizon ;
  horizon = l'écart en semaines (1 = la semaine prochaine).

Une ligne de la table d'apprentissage = (produit, origine, horizon). Ses variables n'utilisent QUE des
informations connues à l'origine (règle anti-fuite, vérifiée par test). Seule exception assumée :
la mise en avant de la semaine cible, planifiée à l'avance par le pharmacien.
Adaptation V3 : la V2 utilisait la promo ; la V3 n'a pas de promo mais des têtes de gondole et des vitrines.

Comme en V2, un modèle par pharmacie :
  1. il apprend sur toutes les cibles AVANT les SEMAINES_DE_TEST dernières semaines ;
  2. on mesure son erreur sur ces semaines cachées, à côté de trois méthodes simples ;
  3. on le ré-entraîne sur tout l'historique et il prévoit les 4 semaines qui suivent les données.
Adaptation V3 : 2 ans de données au lieu de 5, donc 26 semaines de test au lieu de 52.

Sorties :
  analyse_prevision_ventes       demande prévue par pharmacie, produit et semaine (4 semaines à venir)
  analyse_prevision_evaluation   erreur de chaque méthode, par horizon, sur les semaines de test
  analyse_prevision_categories   erreur du modèle par catégorie
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingRegressor

from .lecture import lire_tableau

SEMAINE = dt.timedelta(weeks=1)
HORIZONS = (1, 2, 3, 4)
SEMAINES_DE_TEST = 26
# Il faut 56 semaines d'historique avant une origine (variables « l'an dernier »), plus le test.
SEMAINES_MINIMUM = 56 + SEMAINES_DE_TEST + max(HORIZONS)

# Variables d'entrée du modèle, avec ce qu'elles apportent.
VARIABLES = {
    "horizon": "à combien de semaines on prévoit (plus c'est loin, plus c'est incertain)",
    "demande_0": "demande de la semaine d'origine t (la plus récente connue)",
    "demande_1": "demande en t-1",
    "demande_2": "demande en t-2",
    "demande_3": "demande en t-3",
    "moyenne_4": "moyenne des 4 dernières semaines : le niveau récent",
    "moyenne_12": "moyenne des 12 dernières semaines : le niveau du trimestre",
    "moyenne_52": "moyenne des 52 dernières semaines : le niveau annuel du produit",
    "an_dernier": "demande autour de la semaine cible l'an dernier (moyenne de 3 semaines) : la saison",
    "facteur_niveau": "4 dernières semaines / les mêmes il y a un an : la tendance",
    "naif_saisonnier": "an_dernier x facteur_niveau : la référence sans mise en avant",
    "mise_en_avant_cible": "produit en tête de gondole ou en vitrine la semaine cible (planifié à l'avance)",
    "mise_en_avant_origine": "produit en tête de gondole ou en vitrine la semaine d'origine",
    "numero_semaine_cible": "n° de semaine ISO de la cible (1 à 53)",
    "mois_cible": "mois de la cible",
    "categorie": "catégorie du produit (variable qualitative)",
    "prix_vente_ttc": "prix du produit dans la pharmacie",
}
METHODE_MODELE = "modèle"


# ---------- 1. Table d'apprentissage ----------
def table_apprentissage(ventes: pl.DataFrame, horizons=HORIZONS) -> pl.DataFrame:
    """Une ligne par (produit, semaine d'origine, horizon) : variables du passé + cible.

    ventes : une pharmacie, colonnes code_produit, semaine, demande, mise_en_avant, categorie, prix_vente_ttc.
    shift(k) avec k > 0 regarde k semaines EN ARRIÈRE ; shift(-h) regarde h semaines EN AVANT
    (seulement pour la cible et la mise en avant planifiée).
    over("code_produit") : le calcul est fait produit par produit, jamais d'un produit à l'autre.
    """
    ventes = ventes.sort("code_produit", "semaine")
    demande = pl.col("demande")

    # Variables qui ne dépendent pas de l'horizon : uniquement le passé.
    moyenne_4 = demande.rolling_mean(4).over("code_produit")
    moyenne_4_il_y_a_un_an = demande.shift(52).rolling_mean(4).over("code_produit")
    base = ventes.select(
        "code_produit", "semaine", "categorie", "prix_vente_ttc", "demande", "mise_en_avant",
        *[demande.shift(recul).over("code_produit").alias(f"demande_{recul}") for recul in range(4)],
        *[demande.rolling_mean(nombre_semaines).over("code_produit").alias(f"moyenne_{nombre_semaines}")
          for nombre_semaines in (4, 12, 52)],
        pl.col("mise_en_avant").alias("mise_en_avant_origine"),
        # Aucune demande il y a un an : la tendance est inconnue (case vide).
        pl.when(moyenne_4_il_y_a_un_an > 0).then(moyenne_4 / moyenne_4_il_y_a_un_an).alias("facteur_niveau"),
    )

    morceaux = []
    for horizon in horizons:
        # Autour de la cible c = t + h, l'an dernier : la moyenne de c-53, c-52 et c-51,
        # soit une moyenne sur 3 semaines qui se termine en c-51 (shift(51-h)).
        an_dernier = demande.shift(51 - horizon).rolling_mean(3)
        morceaux.append(base.with_columns(
            pl.lit(horizon, dtype=pl.Int64).alias("horizon"),
            (pl.col("semaine") + horizon * SEMAINE).alias("semaine_cible"),
            an_dernier.over("code_produit").alias("an_dernier"),
            pl.col("mise_en_avant").shift(-horizon).over("code_produit").alias("mise_en_avant_cible"),
            demande.shift(-horizon).over("code_produit").alias("cible"),        # la valeur à prévoir
        ))
    categories_triees = ventes["categorie"].drop_nulls().unique().sort()
    return pl.concat(morceaux).with_columns(
        (pl.col("an_dernier") * pl.col("facteur_niveau").fill_null(1.0)).alias("naif_saisonnier"),
        pl.col("semaine_cible").dt.week().alias("numero_semaine_cible"),
        pl.col("semaine_cible").dt.month().alias("mois_cible"),
        # Chaque catégorie reçoit un numéro, dans l'ordre alphabétique.
        pl.col("categorie").cast(pl.Enum(categories_triees)),
    ).drop("demande", "mise_en_avant").drop_nulls(
        # On garde les lignes dont tout le passé nécessaire existe (au moins 56 semaines d'historique).
        ["demande_3", "moyenne_52", "an_dernier"])


def matrice(table: pl.DataFrame) -> np.ndarray:
    """Les colonnes données au modèle, dans l'ordre de VARIABLES. Une case vide devient NaN, accepté par le modèle."""
    return (table.select(VARIABLES.keys())
            .with_columns(pl.col("categorie").to_physical())        # le numéro de la catégorie
            .cast(pl.Float64).to_numpy())


def decouper(table: pl.DataFrame, debut_test: dt.date):
    """Apprentissage = cibles AVANT debut_test ; test = cibles à partir de debut_test. Jamais au hasard."""
    connues = table.filter(pl.col("cible").is_not_null())
    return connues.filter(pl.col("semaine_cible") < debut_test), connues.filter(pl.col("semaine_cible") >= debut_test)


# ---------- 2. Modèles ----------
def nouveau_modele() -> HistGradientBoostingRegressor:
    """Gradient boosting d'arbres de décision (même famille que XGBoost), réglages de la V2.

    loss="poisson" : adaptée aux comptages (une demande est un entier >= 0).
    """
    return HistGradientBoostingRegressor(loss="poisson", learning_rate=0.05, max_iter=400, max_leaf_nodes=31,
                                         min_samples_leaf=40, l2_regularization=1.0,
                                         categorical_features=[list(VARIABLES).index("categorie")], random_state=0)


def methodes_simples(table: pl.DataFrame) -> dict[str, pl.Series]:
    """Prévisions simples à battre : sans elles, impossible de dire si le modèle apporte quelque chose."""
    return {"naïf (= dernière semaine)": table["demande_0"],
            "moyenne 4 semaines": table["moyenne_4"],
            "naïf saisonnier recalé": table["naif_saisonnier"]}


# ---------- 3. Évaluation ----------
def mesures(reel: pl.Series, prevu: pl.Series) -> dict:
    """MAE : erreur moyenne en unités ; WAPE : erreurs / ventes ; biais : (prévu - réel) / réel (> 0 = surestime)."""
    erreur = prevu - reel
    total = reel.sum()
    return {"mae": float(erreur.abs().mean()),
            "wape_pourcent": float(erreur.abs().sum() / total * 100) if total else None,
            "biais_pourcent": float(erreur.sum() / total * 100) if total else None}


def evaluer(test: pl.DataFrame, previsions: dict[str, pl.Series]) -> pl.DataFrame:
    """Une ligne par (méthode, horizon), plus une ligne « tous » horizons."""
    lignes = []
    for methode, prevu in previsions.items():
        for horizon in test["horizon"].unique().sort():
            est_a_cet_horizon = test["horizon"] == horizon
            lignes.append({"methode": methode, "horizon": str(horizon),
                           **mesures(test["cible"].filter(est_a_cet_horizon), prevu.filter(est_a_cet_horizon))})
        lignes.append({"methode": methode, "horizon": "tous", **mesures(test["cible"], prevu)})
    return pl.DataFrame(lignes, infer_schema_length=None)


# ---------- 4. Une pharmacie ----------
def prevoir_une_pharmacie(ventes: pl.DataFrame, semaines_de_test: int = SEMAINES_DE_TEST):
    """Rend (prévisions futures, évaluation, erreur par catégorie) pour une pharmacie, ou None si trop peu d'historique."""
    table = table_apprentissage(ventes)
    derniere_semaine = ventes["semaine"].max()
    debut_test = derniere_semaine - (semaines_de_test - 1) * SEMAINE
    apprentissage, test = decouper(table, debut_test)
    if apprentissage.is_empty() or test.is_empty():
        return None

    modele = nouveau_modele().fit(matrice(apprentissage), apprentissage["cible"])
    previsions_test = {**methodes_simples(test), METHODE_MODELE: pl.Series(modele.predict(matrice(test)))}
    evaluation = evaluer(test, previsions_test).with_columns(
        pl.lit(debut_test).alias("debut_test"), pl.lit(derniere_semaine).alias("fin_test"))
    test_avec_prevision = test.with_columns(previsions_test[METHODE_MODELE].alias("prevision_du_modele"))
    erreur_par_categorie = pl.DataFrame([
        {"categorie": categorie, **mesures(groupe["cible"], groupe["prevision_du_modele"])}
        for (categorie,), groupe in test_avec_prevision.sort("categorie", maintain_order=True)
        .group_by("categorie", maintain_order=True)], infer_schema_length=None)

    # Ré-apprentissage sur tout l'historique, puis prévision depuis la dernière semaine connue.
    # Les mises en avant après la fin des données ne sont pas connues : supposées absentes, comme la promo en V2.
    connues = table.filter(pl.col("cible").is_not_null())
    modele_final = nouveau_modele().fit(matrice(connues), connues["cible"])
    futur = table.filter(pl.col("semaine") == derniere_semaine).with_columns(pl.col("mise_en_avant_cible").fill_null(0))
    demande_prevue = np.clip(modele_final.predict(matrice(futur)), 0, None).round(1)
    previsions = futur.select(
        "code_produit", "horizon", "semaine_cible", pl.col("demande_0").alias("demande_derniere_semaine"),
        pl.col("moyenne_4").alias("moyenne_4_semaines"), pl.Series("demande_prevue", demande_prevue))
    return previsions, evaluation, erreur_par_categorie


# ---------- 5. Lecture des données d'une pharmacie ----------
REQUETE_VENTES = """
    SELECT ventes.code_produit, ventes.semaine, ventes.demande,
           CASE WHEN diffusions.code_produit IS NULL THEN 0 ELSE 1 END AS mise_en_avant,
           produits.categorie,
           COALESCE(tarifs.prix_vente_ttc, produits.prix_public_conseille_ttc) AS prix_vente_ttc
    FROM fait_ventes_stock_semaine AS ventes
    JOIN dim_produit AS produits ON produits.code_produit = ventes.code_produit
    LEFT JOIN (SELECT DISTINCT code_produit, semaine
               FROM fait_diffusions_semaine
               WHERE code_pharmacie = $code_pharmacie) AS diffusions
           ON diffusions.code_produit = ventes.code_produit AND diffusions.semaine = ventes.semaine
    -- Prix de la dernière année connue.
    LEFT JOIN (SELECT code_produit, arg_max(prix_vente_ttc, annee) AS prix_vente_ttc
               FROM dim_tarif_vente
               WHERE code_pharmacie = $code_pharmacie
               GROUP BY code_produit) AS tarifs
           ON tarifs.code_produit = ventes.code_produit
    WHERE ventes.code_pharmacie = $code_pharmacie
    ORDER BY ventes.code_produit, ventes.semaine
"""

# Tables produites : colonnes et types.
TABLES_PRODUITES = {
    "analyse_prevision_ventes": {
        "code_pharmacie": "VARCHAR", "code_produit": "VARCHAR", "horizon": "BIGINT", "semaine_cible": "DATE",
        "demande_derniere_semaine": "INTEGER", "moyenne_4_semaines": "DOUBLE", "demande_prevue": "DOUBLE"},
    "analyse_prevision_evaluation": {
        "code_pharmacie": "VARCHAR", "methode": "VARCHAR", "horizon": "VARCHAR", "mae": "DOUBLE",
        "wape_pourcent": "DOUBLE", "biais_pourcent": "DOUBLE", "debut_test": "DATE", "fin_test": "DATE"},
    "analyse_prevision_categories": {
        "code_pharmacie": "VARCHAR", "categorie": "VARCHAR", "mae": "DOUBLE", "wape_pourcent": "DOUBLE",
        "biais_pourcent": "DOUBLE"},
}


def calculer(connexion, code_pharmacie: str) -> dict[str, pl.DataFrame]:
    """Prévision d'une pharmacie : {nom de table: lignes}. Vide s'il y a trop peu d'historique."""
    ventes = lire_tableau(connexion, REQUETE_VENTES, {"code_pharmacie": code_pharmacie})
    if ventes["semaine"].n_unique() < SEMAINES_MINIMUM:
        return {}
    resultat = prevoir_une_pharmacie(ventes)
    if resultat is None:
        return {}
    previsions, evaluation, categories = resultat
    erreurs_arrondies = pl.col("mae", "wape_pourcent", "biais_pourcent").cast(pl.Float64).round(2)
    return {"analyse_prevision_ventes": previsions,
            "analyse_prevision_evaluation": evaluation.with_columns(erreurs_arrondies),
            "analyse_prevision_categories": categories.with_columns(erreurs_arrondies)}
