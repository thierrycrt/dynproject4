"""Risque de rupture de stock à 15, 30 et 60 jours, pour chaque produit encore en stock (méthode de la V2).

Méthode (simulation de Monte-Carlo), pharmacie par pharmacie :
  1. Demande prévue : niveau récent (8 semaines) x saisonnalité de la catégorie (méthode « simple » de la V2).
  2. Incertitude : écart-type des erreurs de cette prévision sur les semaines passées.
  3. Approvisionnement : commandes ouvertes + futures commandes selon la règle habituelle du produit
     (en semaines de couverture), avec un retard et un risque de non-livraison tirés de l'historique du fournisseur.
     Une commande reçue à 0 unité est une commande perdue. Après une commande perdue, la suivante l'est plus souvent :
     le risque dépend donc de la dernière livraison du produit.
  4. On simule SIMULATIONS scénarios jour par jour ; la probabilité de rupture à H jours est la part
     des scénarios où le stock atteint 0 avant H jours.

Deux scénarios :
  proba_rupture_XXj        en continuant la politique de commande habituelle
  proba_sans_commande_XXj  si plus aucune commande n'est passée

Les produits déjà en rupture (stock à 0 la dernière semaine) ne sont pas simulés : ils sont comptés à part.

Adaptations V3 :
  - les lignes de commande d'un produit la même semaine sont regroupées (la V2 n'en avait qu'une) ;
  - un produit jamais commandé prend la règle de commande médiane de la pharmacie ;
  - un produit sans vente récente garde une demande plancher de 0,01 par jour ;
  - 1 000 scénarios par produit (5 000 en V2) : 20 pharmacies x 1 500 produits restent calculables.

Sorties :
  analyse_risque_rupture           une ligne par pharmacie et produit en stock
  analyse_risque_rupture_synthese  une ligne par pharmacie : compteurs de la tuile d'accueil
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

HORIZONS = (15, 30, 60)               # jours
SEUIL_PROBABLE = 0.50                 # probabilité >= 50 % : rupture « probable »
SEUIL_A_SURVEILLER = 0.20             # probabilité >= 20 % : « à surveiller »
SIMULATIONS = 1000
SEMAINES_NIVEAU = 8                   # fenêtre du niveau de demande récent
RETARD_MAXIMUM_JOURS = 35             # au-delà, une commande non reçue est considérée perdue
JOURS_SIMULES = max(HORIZONS) + 28    # + 4 semaines : la règle de commande regarde la demande à venir
DEMANDE_PLANCHER_JOUR = 0.01
FOURNISSEUR_INCONNU = {"taux_perte_apres_livraison": 0.0, "taux_perte_apres_perte": 0.0, "retards": np.array([0])}


@dataclass
class Donnees:
    """Les tables d'une pharmacie utiles au calcul.

    ventes      une ligne par produit et par semaine, avec les attributs du produit
    commandes   une ligne par produit commandé une semaine donnée (lignes regroupées)
    receptions  une ligne par commande ci-dessus, reçue (date de la dernière livraison, quantité reçue)
    """
    ventes: pd.DataFrame
    commandes: pd.DataFrame
    receptions: pd.DataFrame

    def avant(self, date: pd.Timestamp) -> "Donnees":
        """Ce que l'on savait à `date` (sert au backtest)."""
        return Donnees(ventes=self.ventes[self.ventes["semaine"] < date],
                       commandes=self.commandes[self.commandes["semaine_commande"] < date],
                       receptions=self.receptions[self.receptions["semaine_reception"] < date])


# ---------- 1. Demande prévue ----------
def numeros_semaine_iso(date_reference: pd.Timestamp, nombre_jours: int) -> np.ndarray:
    """N° de semaine ISO de chaque jour à partir de date_reference (53 ramené à 52)."""
    jours = pd.date_range(date_reference, periods=nombre_jours, freq="D")
    return np.minimum(jours.isocalendar().week.to_numpy(), 52)


def indices_saisonniers(ventes: pd.DataFrame) -> pd.DataFrame:
    """Indice par catégorie et semaine de l'année (1.0 = semaine moyenne), calculé sur la demande."""
    table = ventes.copy()
    moyenne_produit = table.groupby("code_produit")["demande"].transform("mean")
    table["rapport"] = (table["demande"] / moyenne_produit).where(moyenne_produit > 0)
    indices = table.groupby(["categorie", "numero_semaine"])["rapport"].mean().unstack(fill_value=1.0)
    # Moins d'un an de données : les semaines jamais vues gardent un indice de 1 (pas de saison connue).
    indices = indices.reindex(columns=range(1, 54), fill_value=1.0).fillna(1.0)
    indices = indices.T.rolling(3, center=True, min_periods=1).mean().T      # lissage sur 3 semaines
    return indices.div(indices.mean(axis=1), axis=0)


def demande_prevue(donnees: Donnees, date_reference: pd.Timestamp) -> dict:
    """{produit: (demande moyenne par jour sur JOURS_SIMULES jours, écart-type de la demande hebdomadaire)}."""
    indices = indices_saisonniers(donnees.ventes)
    ventes = donnees.ventes.copy()
    ventes["indice"] = indices.stack().reindex(
        pd.MultiIndex.from_frame(ventes[["categorie", "numero_semaine"]])).to_numpy()
    ventes["demande_desaisonnalisee"] = ventes["demande"] / ventes["indice"]
    # Erreur d'une prévision « niveau glissant x saison » sur l'historique, pour tous les produits à la fois.
    niveau_precedent = ventes.groupby("code_produit")["demande_desaisonnalisee"].shift(1)
    niveau_glissant = (niveau_precedent.groupby(ventes["code_produit"]).rolling(SEMAINES_NIVEAU).mean()
                       .reset_index(level=0, drop=True))
    ventes["erreur"] = ventes["demande"] - niveau_glissant * ventes["indice"]
    semaines_a_venir = numeros_semaine_iso(date_reference, JOURS_SIMULES)
    indices_a_venir = {categorie: indices.loc[categorie, semaines_a_venir].to_numpy() for categorie in indices.index}

    # Tableaux numpy : bien plus rapides que pandas pour des calculs sur quelques valeurs par produit.
    demandes = ventes["demande_desaisonnalisee"].to_numpy()
    erreurs = ventes["erreur"].to_numpy()
    categories = ventes["categorie"].to_numpy()
    resultat = {}
    for code_produit, positions in ventes.groupby("code_produit").indices.items():
        niveau = demandes[positions[-SEMAINES_NIVEAU:]].mean()
        erreurs_connues = erreurs[positions]
        erreurs_connues = erreurs_connues[~np.isnan(erreurs_connues)]
        ecart_type = erreurs_connues.std(ddof=1) if len(erreurs_connues) > 1 else 0.0
        ecart_type = max(ecart_type, 0.15 * niveau, 0.1)
        par_jour = niveau * indices_a_venir[categories[positions[0]]] / 7
        resultat[code_produit] = (np.maximum(np.nan_to_num(par_jour), DEMANDE_PLANCHER_JOUR), ecart_type)
    return resultat


# ---------- 2. Fournisseurs, commandes ouvertes, règle de commande ----------
def fiabilite_fournisseurs(donnees: Donnees, date_reference: pd.Timestamp) -> dict:
    """Retards observés (jours) et taux de non-livraison, par fournisseur.

    Deux taux : quand la commande précédente du produit a été livrée, et quand elle a été perdue.
    """
    recues = donnees.receptions[["numero_commande", "semaine_reception", "quantite_recue"]]
    commandes = donnees.commandes.drop(columns=["semaine_reception", "quantite_recue"], errors="ignore").merge(
        recues, on="numero_commande", how="left")
    commandes["retard_jours"] = (commandes["semaine_reception"] - commandes["date_reception_prevue"]).dt.days.clip(lower=0)
    # On ne juge que les commandes dont l'échéance est largement passée.
    jugeables = commandes[commandes["date_reception_prevue"] < date_reference - pd.Timedelta(days=RETARD_MAXIMUM_JOURS)]
    jugeables = jugeables.sort_values(["code_produit", "semaine_commande"])
    # Jamais reçue, ou reçue à 0 unité : la commande est perdue.
    jugeables["est_perdue"] = jugeables["quantite_recue"].fillna(0) <= 0
    jugeables["precedente_est_perdue"] = (jugeables.groupby("code_produit")["est_perdue"].shift(1)
                                          .fillna(False).astype(bool))
    fiabilite = {}
    for code_fournisseur, groupe in jugeables.groupby("code_fournisseur"):
        retards = groupe.loc[~groupe["est_perdue"], "retard_jours"].to_numpy().astype(int)
        apres_livraison = groupe.loc[~groupe["precedente_est_perdue"], "est_perdue"]
        apres_perte = groupe.loc[groupe["precedente_est_perdue"], "est_perdue"]
        taux_apres_livraison = float(apres_livraison.mean()) if len(apres_livraison) else 0.0
        fiabilite[code_fournisseur] = {
            "taux_perte_apres_livraison": taux_apres_livraison,
            "taux_perte_apres_perte": float(apres_perte.mean()) if len(apres_perte) else taux_apres_livraison,
            "retards": retards if len(retards) else np.array([0])}
    return fiabilite


def produits_a_derniere_livraison_vide(donnees: Donnees) -> set[str]:
    """Produits dont la dernière réception connue est à 0 unité : le fournisseur est sans doute en rupture."""
    recues = donnees.commandes[["numero_commande", "code_produit", "semaine_commande"]].merge(
        donnees.receptions[["numero_commande", "quantite_recue"]], on="numero_commande")
    dernieres = recues.sort_values("semaine_commande").groupby("code_produit").tail(1)
    return set(dernieres.loc[dernieres["quantite_recue"] <= 0, "code_produit"])


def commandes_ouvertes(donnees: Donnees, date_reference: pd.Timestamp) -> dict[str, list[tuple[float, int]]]:
    """Commandes passées, pas encore reçues, et encore susceptibles d'arriver.

    Rend {produit: [(quantité commandée, jour d'arrivée prévu compté depuis date_reference), ...]}.
    """
    commandes = donnees.commandes
    ouvertes = commandes[~commandes["numero_commande"].isin(donnees.receptions["numero_commande"])
                         & (commandes["date_reception_prevue"]
                            >= date_reference - pd.Timedelta(days=RETARD_MAXIMUM_JOURS))]
    jours_prevus = (ouvertes["date_reception_prevue"] - date_reference).dt.days
    par_produit: dict[str, list[tuple[float, int]]] = {}
    for code_produit, quantite, jour_prevu in zip(ouvertes["code_produit"], ouvertes["quantite_commandee"],
                                                  jours_prevus):
        par_produit.setdefault(code_produit, []).append((float(quantite), int(jour_prevu)))
    return par_produit


def politique_de_commande(ventes: pd.DataFrame) -> pd.DataFrame:
    """Règle de commande de chaque produit, déduite de l'historique, en semaines de couverture.

    couverture = (stock + en-cours) / demande moyenne des 4 dernières semaines
      couverture_declenchement : on commande sous ce seuil (80e centile des couvertures juste avant commande)
      couverture_visee         : couverture après commande (médiane observée)
    """
    table = ventes.copy()
    table["demande_4_semaines"] = (table.groupby("code_produit")["demande"].rolling(4).mean()
                                   .reset_index(level=0, drop=True))
    table["position_apres"] = table["stock_fin"] + table["en_cours_fournisseur"]
    table["position_avant"] = table["position_apres"] - table["quantite_commandee"]
    commandes = table[(table["quantite_commandee"] > 0) & (table["demande_4_semaines"] > 0)]
    return pd.DataFrame({
        "couverture_declenchement": (commandes["position_avant"] / commandes["demande_4_semaines"])
        .groupby(commandes["code_produit"]).quantile(0.8),
        "couverture_visee": (commandes["position_apres"] / commandes["demande_4_semaines"])
        .groupby(commandes["code_produit"]).median(),
    })


# ---------- 3. Simulation ----------
def tirer_livraison(fiabilite: dict, jour_prevu: int, precedente_est_perdue: np.ndarray,
                    generateur: np.random.Generator):
    """Jour d'arrivée simulé (retard historique) et booléen « livrée », pour chaque scénario."""
    nombre_scenarios = len(precedente_est_perdue)
    retards = fiabilite["retards"]
    if jour_prevu < 0:                          # déjà en retard : retard au moins égal
        retards = retards[retards >= -jour_prevu]
        if len(retards) == 0:
            retards = np.array([-jour_prevu + 7])
    jour = jour_prevu + generateur.choice(retards, size=nombre_scenarios)
    taux_perte = np.where(precedente_est_perdue, fiabilite["taux_perte_apres_perte"],
                          fiabilite["taux_perte_apres_livraison"])
    livree = generateur.random(nombre_scenarios) >= taux_perte
    return np.maximum(jour, 0), livree


def simuler_produit(stock_depart, demande_par_jour, ecart_type_semaine, commandes, fiabilite,
                    nombre_scenarios, generateur, regle=None, delai_jours=14, colis=1,
                    derniere_livraison_vide=False):
    """Simule nombre_scenarios trajectoires de stock, jour par jour.

    commandes : commandes ouvertes du produit, liste de (quantité, jour d'arrivée prévu) ;
    regle=None : scénario « sans nouvelle commande » ;
    regle=(couverture_declenchement, couverture_visee) : chaque lundi, si la couverture prévue est sous le seuil,
    on recommande jusqu'à la couverture visée (arrondi au colis) ;
    derniere_livraison_vide : la dernière réception du produit était à 0 unité.
    Rend (probabilité de rupture par horizon, jour médian de la première rupture).
    """
    horizon_maximum = max(HORIZONS)

    # Demande journalière : loi Gamma (positive, asymétrique, adaptée aux ventes).
    moyenne_jour = demande_par_jour[:horizon_maximum]
    variance_jour = ecart_type_semaine ** 2 / 7
    demande = generateur.gamma(moyenne_jour ** 2 / variance_jour, variance_jour / moyenne_jour,
                               size=(nombre_scenarios, horizon_maximum))
    # Un tableau par jour : la simulation avance jour par jour, les valeurs d'un jour sont côte à côte en mémoire.
    demande = np.ascontiguousarray(demande.T)

    # La dernière ligne reçoit les arrivées après la simulation : elles ne changent pas le résultat.
    livre = np.zeros((horizon_maximum + 1, nombre_scenarios))            # quantités réellement reçues
    sortie_en_cours = np.zeros((horizon_maximum + 1, nombre_scenarios))  # quantités qui quittent l'en-cours
    scenarios = np.arange(nombre_scenarios)
    precedente_est_perdue = np.full(nombre_scenarios, derniere_livraison_vide)

    def planifier(quantite, jour_prevu):
        jour, est_livree = tirer_livraison(fiabilite, jour_prevu, precedente_est_perdue, generateur)
        # Mémoire de chaque scénario, seulement là où une commande est passée.
        a_commande = np.broadcast_to(quantite > 0, nombre_scenarios)
        precedente_est_perdue[a_commande] = ~est_livree[a_commande]
        jour = np.minimum(jour, horizon_maximum)
        # Chaque scénario apparaît une seule fois : l'addition directe est exacte.
        livre[jour, scenarios] += quantite * est_livree
        # Une commande perdue reste « en cours » jusqu'à sa date : le pharmacien l'attend.
        sortie_en_cours[jour, scenarios] += quantite

    en_cours = np.zeros(nombre_scenarios)
    for quantite, jour_prevu in commandes:
        planifier(quantite, jour_prevu)
        en_cours += quantite

    stock = np.full(nombre_scenarios, float(stock_depart))
    premier_jour_rupture = np.full(nombre_scenarios, np.inf)
    for jour in range(horizon_maximum):
        if regle is not None and jour % 7 == 0:          # revue hebdomadaire
            couverture_declenchement, couverture_visee = regle
            demande_hebdomadaire = demande_par_jour[jour:jour + 28].sum() / 4
            position = stock + en_cours
            besoin = np.where(position < couverture_declenchement * demande_hebdomadaire,
                              couverture_visee * demande_hebdomadaire - position, 0)
            quantite = np.ceil(besoin / colis) * colis
            if quantite.any():
                planifier(quantite, jour + delai_jours)
                en_cours += quantite
        stock += livre[jour]
        en_cours -= sortie_en_cours[jour]
        stock -= demande[jour]
        en_rupture = stock <= 0
        if en_rupture.any():
            np.minimum(premier_jour_rupture, jour + 1, out=premier_jour_rupture, where=en_rupture)
            stock[en_rupture] = 0                       # pas de stock négatif : ventes perdues

    return ({horizon: float((premier_jour_rupture <= horizon).mean()) for horizon in HORIZONS},
            float(np.median(premier_jour_rupture)))


# ---------- 4. Résultats d'une pharmacie ----------
def niveau_de_risque(probabilite: float) -> str:
    if probabilite >= SEUIL_PROBABLE:
        return "probable"
    if probabilite >= SEUIL_A_SURVEILLER:
        return "à surveiller"
    return "faible"


def calculer_risques(donnees: Donnees, date_reference: pd.Timestamp | None = None,
                     nombre_scenarios: int = SIMULATIONS, graine: int = 42, sans_commande: bool = True):
    """Rend (résultats par produit en stock, compteurs de la tuile)."""
    derniere_semaine = donnees.ventes["semaine"].max()
    if date_reference is None:
        date_reference = derniere_semaine + pd.Timedelta(days=7)
    demandes = demande_prevue(donnees, date_reference)
    fiabilite = fiabilite_fournisseurs(donnees, date_reference)
    ouvertes = commandes_ouvertes(donnees, date_reference)
    regles = politique_de_commande(donnees.ventes)
    livraisons_vides = produits_a_derniere_livraison_vide(donnees)

    etat = donnees.ventes[donnees.ventes["semaine"] == derniere_semaine].set_index("code_produit")
    deja_en_rupture = etat["stock_fin"] <= 0
    etat = etat[~deja_en_rupture]

    generateur = np.random.default_rng(graine)
    lignes = []
    # Règle de chaque produit ; un produit jamais commandé prend la règle médiane de la pharmacie.
    regles_par_produit = dict(zip(regles.index, zip(regles["couverture_declenchement"], regles["couverture_visee"])))
    regle_mediane = (regles["couverture_declenchement"].median(), regles["couverture_visee"].median())
    for code_produit, produit in zip(etat.index, etat.to_dict("records")):
        demande_par_jour, ecart_type = demandes[code_produit]
        commandes_du_produit = ouvertes.get(code_produit, [])
        commun = dict(stock_depart=produit["stock_fin"], demande_par_jour=demande_par_jour,
                      ecart_type_semaine=ecart_type, commandes=commandes_du_produit,
                      fiabilite=fiabilite.get(produit["code_fournisseur"], FOURNISSEUR_INCONNU),
                      nombre_scenarios=nombre_scenarios, generateur=generateur,
                      derniere_livraison_vide=code_produit in livraisons_vides)
        probas_sans_commande = simuler_produit(**commun)[0] if sans_commande else {}
        probas, jour_median = simuler_produit(
            **commun, regle=regles_par_produit.get(code_produit, regle_mediane),
            delai_jours=int(produit["delai_semaines"]) * 7, colis=int(produit["conditionnement"]))
        demande_jour_4_semaines = float(demande_par_jour[:28].mean())
        lignes.append({
            "code_produit": code_produit, "libelle": produit["libelle"], "categorie": produit["categorie"],
            "marque": produit["marque"], "code_fournisseur": produit["code_fournisseur"],
            "stock_actuel": int(produit["stock_fin"]),
            "en_cours_fournisseur": int(sum(quantite for quantite, _ in commandes_du_produit)),
            "demande_moyenne_jour": round(demande_jour_4_semaines, 2),
            "couverture_jours": round(produit["stock_fin"] / demande_jour_4_semaines, 1),
            **{f"proba_rupture_{horizon}j": round(probas[horizon], 3) for horizon in HORIZONS},
            **{f"risque_{horizon}j": niveau_de_risque(probas[horizon]) for horizon in HORIZONS},
            **{f"proba_sans_commande_{horizon}j": round(probas_sans_commande[horizon], 3)
               for horizon in probas_sans_commande},
            "jour_rupture_median": None if np.isinf(jour_median) else int(jour_median),
        })
    resultats = pd.DataFrame(lignes)
    if not resultats.empty:
        resultats = resultats.sort_values(f"proba_rupture_{HORIZONS[0]}j", ascending=False)
    synthese = {
        "date_calcul": date_reference.date(),
        "ruptures_actuelles": int(deja_en_rupture.sum()),
        "produits_simules": len(resultats),
        **{f"rupture_probable_{horizon}j": int((resultats[f"proba_rupture_{horizon}j"] >= SEUIL_PROBABLE).sum())
           if len(resultats) else 0 for horizon in HORIZONS},
        **{f"a_surveiller_{horizon}j": int(resultats[f"risque_{horizon}j"].eq("à surveiller").sum())
           if len(resultats) else 0 for horizon in HORIZONS},
    }
    return resultats, synthese


# ---------- 5. Lecture des données d'une pharmacie ----------
REQUETE_VENTES = """
    SELECT ventes.code_produit, ventes.semaine, ventes.demande, ventes.stock_fin,
           ventes.en_cours_fournisseur, ventes.quantite_commandee,
           produits.libelle, produits.categorie, produits.marque,
           assortiment.code_fournisseur_habituel AS code_fournisseur,
           CAST(CEIL(assortiment.delai_livraison_jours / 7.0) AS INTEGER) AS delai_semaines,
           CASE WHEN assortiment.type_fournisseur = 'GROSSISTE' THEN 1 ELSE produits.unites_par_colis END
               AS conditionnement
    FROM fait_ventes_stock_semaine AS ventes
    JOIN dim_produit     AS produits    ON produits.code_produit = ventes.code_produit
    JOIN dim_assortiment AS assortiment ON assortiment.code_pharmacie = ventes.code_pharmacie
                                       AND assortiment.code_produit = ventes.code_produit
    WHERE ventes.code_pharmacie = $code_pharmacie
    ORDER BY ventes.code_produit, ventes.semaine
"""

REQUETE_COMMANDES = """
    SELECT * EXCLUDE (code_pharmacie)
    FROM preparation_commandes_semaine
    WHERE code_pharmacie = $code_pharmacie
    ORDER BY code_produit, semaine_commande
"""


def lire_donnees(connexion, code_pharmacie: str) -> Donnees:
    """Les données d'une pharmacie, lues dans la base de travail de la phase 2."""
    ventes = connexion.execute(REQUETE_VENTES, {"code_pharmacie": code_pharmacie}).df()
    ventes["semaine"] = pd.to_datetime(ventes["semaine"])
    ventes["numero_semaine"] = ventes["semaine"].dt.isocalendar()["week"].astype(int)
    commandes = connexion.execute(REQUETE_COMMANDES, {"code_pharmacie": code_pharmacie}).df()
    for colonne in ("semaine_commande", "date_reception_prevue", "date_reception"):
        commandes[colonne] = pd.to_datetime(commandes[colonne])
    # La semaine de réception sert à mesurer les retards (comme en V2).
    commandes["semaine_reception"] = commandes["date_reception"] - pd.to_timedelta(
        commandes["date_reception"].dt.day_of_week, unit="D")
    receptions = commandes[commandes["est_recue"]][["numero_commande", "semaine_reception", "quantite_recue"]].reset_index(
        drop=True)
    return Donnees(ventes=ventes, commandes=commandes, receptions=receptions)


# Tables produites : colonnes et types.
TABLES_PRODUITES = {
    "analyse_risque_rupture": {
        "code_pharmacie": "VARCHAR", "code_produit": "VARCHAR", "libelle": "VARCHAR", "categorie": "VARCHAR",
        "marque": "VARCHAR", "code_fournisseur": "VARCHAR", "stock_actuel": "BIGINT",
        "en_cours_fournisseur": "BIGINT", "demande_moyenne_jour": "DOUBLE", "couverture_jours": "DOUBLE",
        **{f"proba_rupture_{horizon}j": "DOUBLE" for horizon in HORIZONS},
        **{f"risque_{horizon}j": "VARCHAR" for horizon in HORIZONS},
        **{f"proba_sans_commande_{horizon}j": "DOUBLE" for horizon in HORIZONS},
        "jour_rupture_median": "DOUBLE"},
    "analyse_risque_rupture_synthese": {
        "code_pharmacie": "VARCHAR", "date_calcul": "DATE", "ruptures_actuelles": "BIGINT",
        "produits_simules": "BIGINT",
        **{f"rupture_probable_{horizon}j": "BIGINT" for horizon in HORIZONS},
        **{f"a_surveiller_{horizon}j": "BIGINT" for horizon in HORIZONS}},
}


def calculer(connexion, code_pharmacie: str) -> dict[str, pd.DataFrame]:
    """Risque de rupture d'une pharmacie : {nom de table: lignes}."""
    donnees = lire_donnees(connexion, code_pharmacie)
    if donnees.ventes.empty:
        return {}
    resultats, synthese = calculer_risques(donnees)
    return {"analyse_risque_rupture": resultats, "analyse_risque_rupture_synthese": pd.DataFrame([synthese])}
