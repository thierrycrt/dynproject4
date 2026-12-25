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

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

SEMAINE = pd.Timedelta(weeks=1)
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
def table_apprentissage(ventes: pd.DataFrame, horizons=HORIZONS) -> pd.DataFrame:
    """Une ligne par (produit, semaine d'origine, horizon) : variables du passé + cible.

    ventes : une pharmacie, colonnes code_produit, semaine, demande, mise_en_avant, categorie, prix_vente_ttc.
    shift(k) avec k > 0 regarde k semaines EN ARRIÈRE ; shift(-h) regarde h semaines EN AVANT
    (seulement pour la cible et la mise en avant planifiée).
    """
    ventes = ventes.sort_values(["code_produit", "semaine"]).reset_index(drop=True)
    demande_par_produit = ventes.groupby("code_produit")["demande"]

    # Variables qui ne dépendent pas de l'horizon : uniquement le passé.
    base = ventes[["code_produit", "semaine", "categorie", "prix_vente_ttc"]].copy()
    for recul in range(4):
        base[f"demande_{recul}"] = demande_par_produit.shift(recul)
    for nombre_semaines in (4, 12, 52):
        base[f"moyenne_{nombre_semaines}"] = (demande_par_produit.rolling(nombre_semaines).mean()
                                              .reset_index(level=0, drop=True))
    base["mise_en_avant_origine"] = ventes["mise_en_avant"]
    demande_il_y_a_un_an = demande_par_produit.shift(52)
    moyenne_4_il_y_a_un_an = (demande_il_y_a_un_an.groupby(ventes["code_produit"]).rolling(4).mean()
                              .reset_index(level=0, drop=True))
    base["facteur_niveau"] = base["moyenne_4"] / moyenne_4_il_y_a_un_an

    morceaux = []
    for horizon in horizons:
        table = base.copy()
        table["horizon"] = horizon
        table["semaine_cible"] = table["semaine"] + horizon * SEMAINE
        # Autour de la cible c = t + h, l'an dernier : c-53, c-52, c-51, soit shift(53-h), shift(52-h), shift(51-h).
        table["an_dernier"] = (demande_par_produit.shift(53 - horizon) + demande_par_produit.shift(52 - horizon)
                               + demande_par_produit.shift(51 - horizon)) / 3
        table["mise_en_avant_cible"] = ventes.groupby("code_produit")["mise_en_avant"].shift(-horizon)
        table["cible"] = demande_par_produit.shift(-horizon)        # la valeur à prévoir
        morceaux.append(table)
    tout = pd.concat(morceaux, ignore_index=True)

    tout["facteur_niveau"] = tout["facteur_niveau"].replace([np.inf, -np.inf], np.nan)
    tout["naif_saisonnier"] = tout["an_dernier"] * tout["facteur_niveau"].fillna(1.0)
    tout["numero_semaine_cible"] = tout["semaine_cible"].dt.isocalendar()["week"].astype(int)
    tout["mois_cible"] = tout["semaine_cible"].dt.month
    tout["categorie"] = tout["categorie"].astype("category")
    # On garde les lignes dont tout le passé nécessaire existe (au moins 56 semaines d'historique).
    return tout.dropna(subset=["demande_3", "moyenne_52", "an_dernier"]).reset_index(drop=True)


def matrice(table: pd.DataFrame) -> pd.DataFrame:
    """Les colonnes données au modèle, dans l'ordre de VARIABLES."""
    return table[list(VARIABLES)]


def decouper(table: pd.DataFrame, debut_test: pd.Timestamp):
    """Apprentissage = cibles AVANT debut_test ; test = cibles à partir de debut_test. Jamais au hasard."""
    connues = table["cible"].notna()
    apprentissage = table[connues & (table["semaine_cible"] < debut_test)]
    test = table[connues & (table["semaine_cible"] >= debut_test)]
    return apprentissage, test


# ---------- 2. Modèles ----------
def nouveau_modele() -> HistGradientBoostingRegressor:
    """Gradient boosting d'arbres de décision (même famille que XGBoost), réglages de la V2.

    loss="poisson" : adaptée aux comptages (une demande est un entier >= 0).
    """
    return HistGradientBoostingRegressor(loss="poisson", learning_rate=0.05, max_iter=400, max_leaf_nodes=31,
                                         min_samples_leaf=40, l2_regularization=1.0,
                                         categorical_features="from_dtype", random_state=0)


def methodes_simples(table: pd.DataFrame) -> dict:
    """Prévisions simples à battre : sans elles, impossible de dire si le modèle apporte quelque chose."""
    return {"naïf (= dernière semaine)": table["demande_0"],
            "moyenne 4 semaines": table["moyenne_4"],
            "naïf saisonnier recalé": table["naif_saisonnier"]}


# ---------- 3. Évaluation ----------
def mesures(reel: pd.Series, prevu: pd.Series) -> dict:
    """MAE : erreur moyenne en unités ; WAPE : erreurs / ventes ; biais : (prévu - réel) / réel (> 0 = surestime)."""
    erreur = prevu - reel
    total = reel.sum()
    return {"mae": float(erreur.abs().mean()),
            "wape_pourcent": float(erreur.abs().sum() / total * 100) if total else np.nan,
            "biais_pourcent": float(erreur.sum() / total * 100) if total else np.nan}


def evaluer(test: pd.DataFrame, previsions: dict) -> pd.DataFrame:
    """Une ligne par (méthode, horizon), plus une ligne « tous » horizons."""
    lignes = []
    for methode, prevu in previsions.items():
        groupes = [(str(horizon), index) for horizon, index in test.groupby("horizon").groups.items()]
        for horizon, index in groupes + [("tous", test.index)]:
            lignes.append({"methode": methode, "horizon": horizon, **mesures(test.loc[index, "cible"], prevu.loc[index])})
    return pd.DataFrame(lignes)


# ---------- 4. Une pharmacie ----------
def prevoir_une_pharmacie(ventes: pd.DataFrame, semaines_de_test: int = SEMAINES_DE_TEST):
    """Rend (prévisions futures, évaluation, erreur par catégorie) pour une pharmacie, ou None si trop peu d'historique."""
    table = table_apprentissage(ventes)
    derniere_semaine = ventes["semaine"].max()
    debut_test = derniere_semaine - (semaines_de_test - 1) * SEMAINE
    apprentissage, test = decouper(table, debut_test)
    if apprentissage.empty or test.empty:
        return None

    modele = nouveau_modele().fit(matrice(apprentissage), apprentissage["cible"])
    previsions_test = {**methodes_simples(test),
                       METHODE_MODELE: pd.Series(modele.predict(matrice(test)), index=test.index)}
    evaluation = evaluer(test, previsions_test)
    evaluation["debut_test"] = debut_test.date()
    evaluation["fin_test"] = derniere_semaine.date()
    erreur_par_categorie = pd.DataFrame([
        {"categorie": categorie, **mesures(groupe["cible"], previsions_test[METHODE_MODELE].loc[groupe.index])}
        for categorie, groupe in test.groupby("categorie", observed=True)])

    # Ré-apprentissage sur tout l'historique, puis prévision depuis la dernière semaine connue.
    # Les mises en avant après la fin des données ne sont pas connues : supposées absentes, comme la promo en V2.
    connues = table[table["cible"].notna()]
    modele_final = nouveau_modele().fit(matrice(connues), connues["cible"])
    futur = table[table["semaine"] == derniere_semaine].copy()
    futur["mise_en_avant_cible"] = futur["mise_en_avant_cible"].fillna(0)
    futur["demande_prevue"] = np.clip(modele_final.predict(matrice(futur)), 0, None).round(1)
    previsions = futur[["code_produit", "horizon", "semaine_cible", "demande_0", "moyenne_4", "demande_prevue"]].rename(
        columns={"demande_0": "demande_derniere_semaine", "moyenne_4": "moyenne_4_semaines"})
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


def calculer(connexion, code_pharmacie: str) -> dict[str, pd.DataFrame]:
    """Prévision d'une pharmacie : {nom de table: lignes}. Vide s'il y a trop peu d'historique."""
    ventes = connexion.execute(REQUETE_VENTES, {"code_pharmacie": code_pharmacie}).df()
    ventes["semaine"] = pd.to_datetime(ventes["semaine"])
    if ventes["semaine"].nunique() < SEMAINES_MINIMUM:
        return {}
    resultat = prevoir_une_pharmacie(ventes)
    if resultat is None:
        return {}
    previsions, evaluation, categories = resultat
    for table in (evaluation, categories):
        for colonne in ("mae", "wape_pourcent", "biais_pourcent"):
            table[colonne] = table[colonne].astype(float).round(2)
    return {"analyse_prevision_ventes": previsions, "analyse_prevision_evaluation": evaluation,
            "analyse_prevision_categories": categories}
