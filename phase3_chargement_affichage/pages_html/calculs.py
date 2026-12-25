"""Calculs des 3 pages HTML reprises de la V2 : moyenne des ventes d'un produit, ventes d'une tête de gondole,
ventes de toutes les têtes de gondole (parc).

Les tables viennent de la phase 2, chargées dans la base DuckDB de la phase 3 :
  fait_ventes_stock_semaine, fait_diffusions, fait_diffusions_semaine, analyse_semaines_mises_en_avant,
  dim_assortiment, dim_produit, dim_emplacement, dim_tarif_vente.
On choisit une pharmacie et une période (les N dernières semaines), puis on assemble les chiffres
avec les mêmes règles que la V2. Toutes les valeurs reçues passent en paramètres SQL (« ? »).

L'API (api/routes_analyses_v2.py et api/analyses_v2.py) lit ce module : il n'y a plus de copie des calculs.

Vocabulaire :
  semaine « diffusee » : le produit est en tête de gondole ou en vitrine ;
  semaine « apres »    : une des 4 semaines qui suivent une diffusion ;
  semaine « hors »     : les autres ;
  référence            : ventes attendues sans mise en avant (phase 2, méthode de la V2) ;
  semaine « utilisable » : sans rupture (une semaine en rupture ne peut pas mesurer l'effet de la mise en avant).
"""
from __future__ import annotations

import pandas as pd

SEMAINE = pd.Timedelta(weeks=1)
# Hypothèse de la V2 : aucun coût d'écran dans les données. Coût d'une semaine de diffusion d'UN produit
# sur UN emplacement, en euros. Sert uniquement à la rentabilité = CA additionnel / coût.
COUT_SEMAINE_DIFFUSION = 100.0
LIBELLES_TYPES = {"TETE_DE_GONDOLE": "Tête de gondole", "VITRINE": "Vitrine"}


def lire(connexion, texte_sql: str, parametres: list | None = None) -> pd.DataFrame:
    return connexion.execute(texte_sql, parametres or []).df()


def pourcentage_ecart(observe: float, reference: float) -> int | None:
    """observé / référence - 1, en % arrondi ; None si la référence est nulle."""
    return round((observe / reference - 1) * 100) if reference and reference > 0 else None


def arrondi(valeur, decimales: int = 1):
    return None if valeur is None or pd.isna(valeur) else round(float(valeur), decimales)


# ---------------------------------------------------------------------------------- période
def periode(connexion, nombre_semaines: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Les nombre_semaines dernières semaines complètes : (premier lundi, dernier lundi)."""
    fin = pd.Timestamp(lire(connexion, "SELECT MAX(semaine) AS fin FROM fait_ventes_stock_semaine").fin.iloc[0])
    return fin - (nombre_semaines - 1) * SEMAINE, fin


def mois_partiels(debut: pd.Timestamp, fin: pd.Timestamp) -> list[str]:
    """Mois de début et de fin coupés par la période (une semaine compte pour le mois de son lundi)."""
    partiels = []
    if (debut - SEMAINE).to_period("M") == debut.to_period("M"):
        partiels.append(str(debut.to_period("M")))
    if (fin + SEMAINE).to_period("M") == fin.to_period("M"):
        partiels.append(str(fin.to_period("M")))
    return partiels


# ---------------------------------------------------------------------------------- choix
def produits_de_la_pharmacie(connexion, code_pharmacie: str, texte: str | None, nombre: int) -> pd.DataFrame:
    """Produits de l'assortiment, les plus mis en avant d'abord ; filtre facultatif sur le code ou le libellé."""
    return lire(connexion, """
        SELECT produits.code_produit, produits.libelle, produits.categorie, produits.marque,
               COUNT(DISTINCT diffusions.code_diffusion) AS nombre_diffusions
        FROM dim_assortiment AS assortiment
        JOIN dim_produit AS produits ON produits.code_produit = assortiment.code_produit
        LEFT JOIN fait_diffusions AS diffusions
               ON diffusions.code_pharmacie = assortiment.code_pharmacie
              AND diffusions.code_produit = assortiment.code_produit
        WHERE assortiment.code_pharmacie = ?
          AND (? IS NULL OR produits.code_produit ILIKE '%' || ? || '%' OR produits.libelle ILIKE '%' || ? || '%')
        GROUP BY ALL
        ORDER BY nombre_diffusions DESC, produits.code_produit
        LIMIT ?""", [code_pharmacie, texte, texte, texte, nombre])


def emplacements_de_la_pharmacie(connexion, code_pharmacie: str) -> pd.DataFrame:
    tableau = lire(connexion, """
        SELECT emplacements.code_emplacement, emplacements.type_emplacement, emplacements.libelle_emplacement,
               COUNT(diffusions.code_diffusion) AS nombre_diffusions
        FROM dim_emplacement AS emplacements
        LEFT JOIN fait_diffusions AS diffusions ON diffusions.code_emplacement = emplacements.code_emplacement
        WHERE emplacements.code_pharmacie = ?
        GROUP BY ALL ORDER BY emplacements.code_emplacement""", [code_pharmacie])
    tableau["type_emplacement"] = tableau["type_emplacement"].map(LIBELLES_TYPES)
    return tableau


def produit_existe(connexion, code_pharmacie: str, code_produit: str) -> bool:
    return not lire(connexion, "SELECT 1 FROM dim_assortiment WHERE code_pharmacie = ? AND code_produit = ?",
                    [code_pharmacie, code_produit]).empty


def emplacement_existe(connexion, code_pharmacie: str, code_emplacement: str) -> bool:
    return not lire(connexion, "SELECT 1 FROM dim_emplacement WHERE code_pharmacie = ? AND code_emplacement = ?",
                    [code_pharmacie, code_emplacement]).empty


# ---------------------------------------------------------------------------------- semaines
def semaines_des_produits(connexion, code_pharmacie: str, debut, fin, codes_produits: list[str] | None = None):
    """Une ligne par produit et par semaine de la période : ventes, rupture, statut et référence."""
    tableau = lire(connexion, """
        SELECT ventes.code_produit, ventes.semaine, ventes.quantite_vendue, ventes.montant_ttc, ventes.ventes_perdues,
               ventes.est_en_rupture, COALESCE(statuts.statut, 'hors') AS statut,
               statuts.reference_sans_mise_en_avant AS reference
        FROM fait_ventes_stock_semaine AS ventes
        LEFT JOIN analyse_semaines_mises_en_avant AS statuts
               ON statuts.code_pharmacie = ventes.code_pharmacie AND statuts.code_produit = ventes.code_produit
              AND statuts.semaine = ventes.semaine
        WHERE ventes.code_pharmacie = ? AND ventes.semaine BETWEEN ? AND ?
          AND (? IS NULL OR list_contains(?, ventes.code_produit))
        ORDER BY ventes.code_produit, ventes.semaine""",
                   [code_pharmacie, debut.date(), fin.date(), codes_produits, codes_produits])
    tableau["semaine"] = pd.to_datetime(tableau["semaine"])
    return tableau


def blocs_de_semaines(semaines) -> list[list[pd.Timestamp]]:
    """Semaines qui se suivent, regroupées : [[s1, s2], [s7]]."""
    blocs: list[list[pd.Timestamp]] = []
    for semaine in sorted(semaines):
        if blocs and semaine - blocs[-1][-1] == SEMAINE:
            blocs[-1].append(semaine)
        else:
            blocs.append([semaine])
    return blocs


def diffusions_de_la_periode(connexion, code_pharmacie: str, debut, fin, code_produit: str | None = None,
                             code_emplacement: str | None = None) -> pd.DataFrame:
    """Diffusions qui commencent dans la période, avec leur emplacement et leur campagne."""
    tableau = lire(connexion, """
        SELECT diffusions.code_diffusion, diffusions.code_produit, produits.libelle, diffusions.code_emplacement,
               diffusions.type_emplacement, emplacements.libelle_emplacement, diffusions.code_campagne,
               diffusions.date_debut, diffusions.date_fin, diffusions.nombre_semaines
        FROM fait_diffusions AS diffusions
        JOIN dim_emplacement AS emplacements ON emplacements.code_emplacement = diffusions.code_emplacement
        JOIN dim_produit AS produits ON produits.code_produit = diffusions.code_produit
        WHERE diffusions.code_pharmacie = ? AND diffusions.date_debut BETWEEN ? AND ?
          AND (? IS NULL OR diffusions.code_produit = ?) AND (? IS NULL OR diffusions.code_emplacement = ?)
        ORDER BY diffusions.date_debut, diffusions.code_produit""",
                   [code_pharmacie, debut.date(), fin.date(), code_produit, code_produit,
                    code_emplacement, code_emplacement])
    tableau["date_debut"] = pd.to_datetime(tableau["date_debut"])
    tableau["date_fin"] = pd.to_datetime(tableau["date_fin"])
    tableau["type_emplacement"] = tableau["type_emplacement"].map(LIBELLES_TYPES)
    return tableau


def chiffres_des_diffusions(diffusions: pd.DataFrame, semaines: pd.DataFrame) -> list[dict]:
    """Pour chaque diffusion : ventes de ses semaines (dans la période), référence, écart, rupture."""
    par_cle = semaines.set_index(["code_produit", "semaine"])
    lignes = []
    for diffusion in diffusions.itertuples():
        cles = [(diffusion.code_produit, diffusion.date_debut + rang * SEMAINE) for rang in range(diffusion.nombre_semaines)]
        ses_semaines = par_cle.reindex(cles).dropna(subset=["quantite_vendue"])
        vendu = float(ses_semaines["quantite_vendue"].sum())
        reference = float(ses_semaines["reference"].sum())
        lignes.append({
            "code_diffusion": diffusion.code_diffusion, "code_produit": diffusion.code_produit,
            "libelle": diffusion.libelle, "code_emplacement": diffusion.code_emplacement,
            "emplacement": diffusion.libelle_emplacement, "type_emplacement": diffusion.type_emplacement,
            "campagne": diffusion.code_campagne if isinstance(diffusion.code_campagne, str) else None,
            "date_debut": diffusion.date_debut.date(), "date_fin": diffusion.date_fin.date(),
            "nombre_semaines": int(diffusion.nombre_semaines),
            "quantite_vendue": int(vendu), "montant_ttc": round(float(ses_semaines["montant_ttc"].sum()), 2),
            "reference": round(reference, 1) if reference > 0 else None,
            "ecart_pourcent": pourcentage_ecart(vendu, reference),
            "rupture": bool(ses_semaines["est_en_rupture"].astype(bool).any()),
        })
    return lignes


# ---------------------------------------------------------------------------------- fiche produit
def fiche_produit(connexion, code_pharmacie: str, code_produit: str, nombre_semaines: int) -> dict:
    """Tout ce qu'affiche la fiche produit de la V2, pour une pharmacie."""
    debut, fin = periode(connexion, nombre_semaines)
    identite = lire(connexion, """
        SELECT produits.code_produit, produits.libelle, produits.categorie, produits.marque,
               assortiment.code_fournisseur_habituel AS code_fournisseur,
               (SELECT arg_max(prix_vente_ttc, annee) FROM dim_tarif_vente AS tarifs
                WHERE tarifs.code_pharmacie = assortiment.code_pharmacie
                  AND tarifs.code_produit = assortiment.code_produit) AS prix_vente_ttc
        FROM dim_assortiment AS assortiment
        JOIN dim_produit AS produits ON produits.code_produit = assortiment.code_produit
        WHERE assortiment.code_pharmacie = ? AND assortiment.code_produit = ?""",
                    [code_pharmacie, code_produit]).iloc[0]
    semaines = semaines_des_produits(connexion, code_pharmacie, debut, fin, [code_produit])
    diffusions = diffusions_de_la_periode(connexion, code_pharmacie, debut, fin, code_produit=code_produit)
    liste_diffusions = chiffres_des_diffusions(diffusions, semaines)

    # Bandes : blocs de semaines diffusées dans la période, avec leur écart à la référence.
    diffusees = semaines[semaines["statut"] == "diffusee"].set_index("semaine")
    bandes = []
    for bloc in blocs_de_semaines(diffusees.index):
        vendu, reference = diffusees.loc[bloc, "quantite_vendue"].sum(), diffusees.loc[bloc, "reference"].sum()
        bandes.append({"debut": bloc[0].date(), "fin": bloc[-1].date(),
                       "ecart_pourcent": pourcentage_ecart(vendu, reference)})

    # Indicateurs (comme la V2 ; sans promo, la V3 n'en a pas).
    est_diffusee = semaines["statut"].eq("diffusee")
    est_utilisable = est_diffusee & ~semaines["est_en_rupture"].astype(bool)
    reference_utilisable = semaines.loc[est_utilisable, "reference"].sum()
    moyenne_diffusion = semaines.loc[est_diffusee, "quantite_vendue"].mean() if est_diffusee.any() else None
    moyenne_hors = semaines.loc[semaines["statut"].eq("hors"), "quantite_vendue"].mean()
    types = [diffusion["type_emplacement"] for diffusion in liste_diffusions]
    indicateurs = {
        "quantite_vendue": int(semaines["quantite_vendue"].sum()),
        "montant_ttc": round(float(semaines["montant_ttc"].sum()), 2),
        "nombre_diffusions": len(liste_diffusions),
        "nombre_diffusions_tete_de_gondole": types.count("Tête de gondole"),
        "nombre_diffusions_vitrine": types.count("Vitrine"),
        "nombre_semaines_diffusion": int(est_diffusee.sum()),
        "montant_pendant_diffusion": round(float(semaines.loc[est_diffusee, "montant_ttc"].sum()), 2),
        "moyenne_semaine_diffusion": arrondi(moyenne_diffusion),
        "moyenne_semaine_hors_diffusion": arrondi(moyenne_hors),
        "ecart_brut_pourcent": (pourcentage_ecart(moyenne_diffusion, moyenne_hors)
                                if moyenne_diffusion is not None and not pd.isna(moyenne_hors) else None),
        "ecart_reference_pourcent": pourcentage_ecart(semaines.loc[est_utilisable, "quantite_vendue"].sum(),
                                                      reference_utilisable),
        "nombre_semaines_diffusion_en_rupture": int((est_diffusee & semaines["est_en_rupture"].astype(bool)).sum()),
        "nombre_semaines_rupture": int(semaines["est_en_rupture"].astype(bool).sum()),
        "ventes_perdues": int(semaines["ventes_perdues"].sum()),
    }

    # Mois par mois : ventes des semaines diffusées et des autres semaines.
    semaines["mois"] = semaines["semaine"].dt.strftime("%Y-%m")
    partiels = mois_partiels(debut, fin)
    mois = []
    for nom_mois, groupe in semaines.groupby("mois"):
        diffuse = groupe["statut"].eq("diffusee")
        mois.append({"mois": nom_mois, "nombre_semaines": len(groupe), "nombre_semaines_diffusion": int(diffuse.sum()),
                     "quantite_totale": int(groupe["quantite_vendue"].sum()),
                     "quantite_avec_diffusion": int(groupe.loc[diffuse, "quantite_vendue"].sum()),
                     "montant_ttc": round(float(groupe["montant_ttc"].sum()), 2), "partiel": nom_mois in partiels})

    return {
        "code_pharmacie": code_pharmacie, "debut": debut.date(), "fin": fin.date(),
        "produit": {"code_produit": identite["code_produit"], "libelle": identite["libelle"],
                    "categorie": identite["categorie"], "marque": identite["marque"],
                    "code_fournisseur": identite["code_fournisseur"],
                    "prix_vente_ttc": arrondi(identite["prix_vente_ttc"], 2)},
        "indicateurs": indicateurs,
        "semaines": [{"semaine": ligne.semaine.date(), "quantite_vendue": int(ligne.quantite_vendue),
                      "montant_ttc": round(float(ligne.montant_ttc), 2), "statut": ligne.statut,
                      "reference": arrondi(ligne.reference), "rupture": bool(ligne.est_en_rupture),
                      "ventes_perdues": int(ligne.ventes_perdues)} for ligne in semaines.itertuples()],
        "bandes": bandes, "mois": mois, "diffusions": liste_diffusions,
    }


# ---------------------------------------------------------------------------------- emplacements et parc
def semaines_sur_les_emplacements(connexion, code_pharmacie: str, debut, fin) -> pd.DataFrame:
    """Une ligne par emplacement, produit et semaine diffusée (diffusions qui commencent dans la période).

    Chaque ligne porte les ventes du produit cette semaine-là, sa référence, et son rythme hors mise en avant
    (moyenne de ses semaines « hors » de la période) : comme la V2.
    """
    tableau = lire(connexion, """
        WITH diffusions_periode AS (
            SELECT * FROM fait_diffusions
            WHERE code_pharmacie = ? AND date_debut BETWEEN ? AND ?
        ),
        semaines_diffusees AS (
            SELECT diffusions_semaine.code_emplacement, diffusions_semaine.code_produit, diffusions_semaine.semaine,
                   MIN(diffusions_semaine.code_diffusion) AS code_diffusion
            FROM fait_diffusions_semaine AS diffusions_semaine
            JOIN diffusions_periode USING (code_diffusion)
            GROUP BY ALL
        ),
        rythme_hors AS (
            SELECT ventes.code_produit, AVG(ventes.quantite_vendue) AS moyenne_hors
            FROM fait_ventes_stock_semaine AS ventes
            LEFT JOIN analyse_semaines_mises_en_avant AS statuts
                   ON statuts.code_pharmacie = ventes.code_pharmacie AND statuts.code_produit = ventes.code_produit
                  AND statuts.semaine = ventes.semaine
            WHERE ventes.code_pharmacie = ? AND ventes.semaine BETWEEN ? AND ? AND statuts.statut IS NULL
            GROUP BY ventes.code_produit
        )
        SELECT semaines_diffusees.*, ventes.quantite_vendue, ventes.montant_ttc, ventes.ventes_perdues,
               ventes.est_en_rupture, statuts.reference_sans_mise_en_avant AS reference, rythme_hors.moyenne_hors,
               COALESCE(tarifs.prix_vente_ttc, produits.prix_public_conseille_ttc) AS prix_catalogue
        FROM semaines_diffusees
        JOIN fait_ventes_stock_semaine AS ventes
          ON ventes.code_pharmacie = ? AND ventes.code_produit = semaines_diffusees.code_produit
         AND ventes.semaine = semaines_diffusees.semaine
        LEFT JOIN analyse_semaines_mises_en_avant AS statuts
               ON statuts.code_pharmacie = ventes.code_pharmacie AND statuts.code_produit = ventes.code_produit
              AND statuts.semaine = ventes.semaine
        LEFT JOIN rythme_hors ON rythme_hors.code_produit = semaines_diffusees.code_produit
        JOIN dim_produit AS produits ON produits.code_produit = semaines_diffusees.code_produit
        LEFT JOIN (SELECT code_produit, arg_max(prix_vente_ttc, annee) AS prix_vente_ttc FROM dim_tarif_vente
                   WHERE code_pharmacie = ? GROUP BY code_produit) AS tarifs
               ON tarifs.code_produit = semaines_diffusees.code_produit
        WHERE semaines_diffusees.semaine <= ?""",
                   [code_pharmacie, debut.date(), fin.date(), code_pharmacie, debut.date(), fin.date(),
                    code_pharmacie, code_pharmacie, fin.date()])
    tableau["semaine"] = pd.to_datetime(tableau["semaine"])
    tableau["est_utilisable"] = ~tableau["est_en_rupture"].astype(bool)
    return tableau


def indicateurs_emplacement(semaines: pd.DataFrame, nombre_diffusions: int, nombre_semaines_periode: int) -> dict:
    utilisables = semaines[semaines["est_utilisable"]]
    reference = utilisables["reference"].sum()
    attendu = semaines["moyenne_hors"].sum()
    vendu = semaines["quantite_vendue"].sum()
    occupees = semaines["semaine"].nunique()
    return {
        "nombre_produits": int(semaines["code_produit"].nunique()),
        "nombre_diffusions": nombre_diffusions,
        "nombre_semaines_occupees": int(occupees),
        "taux_occupation_pourcent": round(occupees / nombre_semaines_periode * 100),
        "nombre_semaines_produit": len(semaines),
        "quantite_vendue": int(vendu),
        "montant_ttc": round(float(semaines["montant_ttc"].sum()), 2),
        "ecart_brut_pourcent": pourcentage_ecart(vendu, attendu),
        "ecart_reference_pourcent": pourcentage_ecart(utilisables["quantite_vendue"].sum(), reference),
        "gain_estime_unites": int(round(utilisables["quantite_vendue"].sum() - reference)) if reference > 0 else None,
        "nombre_semaines_rupture": int(semaines["est_en_rupture"].astype(bool).sum()),
        "ventes_perdues": int(semaines["ventes_perdues"].sum()),
        "produits_maximum_meme_semaine": int(semaines.groupby("semaine").size().max()) if len(semaines) else 0,
    }


def fiche_emplacement(connexion, code_pharmacie: str, code_emplacement: str, nombre_semaines: int) -> dict:
    """Tout ce qu'affiche la fiche emplacement de la V2 : produits passés sur l'emplacement et leurs ventes."""
    debut, fin = periode(connexion, nombre_semaines)
    emplacement = lire(connexion, "SELECT * FROM dim_emplacement WHERE code_emplacement = ?", [code_emplacement]).iloc[0]
    toutes = semaines_sur_les_emplacements(connexion, code_pharmacie, debut, fin)
    semaines = toutes[toutes["code_emplacement"] == code_emplacement]
    diffusions = diffusions_de_la_periode(connexion, code_pharmacie, debut, fin, code_emplacement=code_emplacement)

    # Par produit.
    par_produit = []
    for code_produit, groupe in semaines.groupby("code_produit"):
        utilisables = groupe[groupe["est_utilisable"]]
        par_produit.append({
            "code_produit": code_produit,
            "libelle": diffusions.loc[diffusions["code_produit"] == code_produit, "libelle"].iloc[0]
            if (diffusions["code_produit"] == code_produit).any() else code_produit,
            "nombre_diffusions": int(groupe["code_diffusion"].nunique()), "nombre_semaines": len(groupe),
            "quantite_vendue": int(groupe["quantite_vendue"].sum()),
            "montant_ttc": round(float(groupe["montant_ttc"].sum()), 2),
            "reference": round(float(groupe["reference"].sum()), 1),
            "ecart_reference_pourcent": pourcentage_ecart(utilisables["quantite_vendue"].sum(),
                                                          utilisables["reference"].sum()),
            "moyenne_hors_diffusion": arrondi(groupe["moyenne_hors"].iloc[0]),
            "ecart_brut_pourcent": pourcentage_ecart(groupe["quantite_vendue"].sum(), groupe["moyenne_hors"].sum()),
            "nombre_semaines_rupture": int(groupe["est_en_rupture"].astype(bool).sum()),
            "ventes_perdues": int(groupe["ventes_perdues"].sum()),
        })
    par_produit.sort(key=lambda ligne: -ligne["quantite_vendue"])
    ordre_produits = {ligne["code_produit"]: rang for rang, ligne in enumerate(par_produit)}

    # Semaine par semaine (occupation) : ventes et référence de tous les produits présents.
    toutes_semaines = pd.date_range(debut, fin, freq="7D")
    par_semaine = semaines.groupby("semaine").agg(quantite_vendue=("quantite_vendue", "sum"),
                                                 reference=("reference", "sum"),
                                                 nombre_produits=("code_produit", "nunique"))
    par_semaine = par_semaine.reindex(toutes_semaines)

    # Table des diffusions, et « le produit était-il aussi sur un autre emplacement la même semaine ? »
    semaines_produits = semaines_des_produits(connexion, code_pharmacie, debut, fin,
                                              sorted(diffusions["code_produit"].unique()) or None)
    liste_diffusions = chiffres_des_diffusions(diffusions, semaines_produits) if len(diffusions) else []
    ailleurs = set(zip(toutes.loc[toutes["code_emplacement"] != code_emplacement, "code_produit"],
                       toutes.loc[toutes["code_emplacement"] != code_emplacement, "semaine"]))
    for diffusion in liste_diffusions:
        lundi = pd.Timestamp(diffusion["date_debut"])
        diffusion["aussi_ailleurs"] = any((diffusion["code_produit"], lundi + rang * SEMAINE) in ailleurs
                                          for rang in range(diffusion["nombre_semaines"]))

    return {
        "code_pharmacie": code_pharmacie, "debut": debut.date(), "fin": fin.date(),
        "emplacement": {"code_emplacement": code_emplacement, "libelle": emplacement["libelle_emplacement"],
                        "type_emplacement": LIBELLES_TYPES.get(emplacement["type_emplacement"])},
        "indicateurs": indicateurs_emplacement(semaines, len(diffusions), nombre_semaines),
        "par_produit": par_produit,
        "semaines": [{"semaine": semaine.date(),
                      "quantite_vendue": None if pd.isna(ligne.quantite_vendue) else int(ligne.quantite_vendue),
                      "reference": None if pd.isna(ligne.quantite_vendue) else arrondi(ligne.reference),
                      # Les produits présents cette semaine, dans l'ordre du tableau par produit (couleurs).
                      "produits": [{"code_produit": produit.code_produit, "quantite_vendue": int(produit.quantite_vendue),
                                    "rupture": bool(produit.est_en_rupture)}
                                   for produit in semaines[semaines["semaine"] == semaine]
                                   .sort_values("code_produit", key=lambda codes: codes.map(ordre_produits))
                                   .itertuples()]}
                     for semaine, ligne in zip(par_semaine.index, par_semaine.itertuples())],
        "diffusions": liste_diffusions,
    }


def valoriser(semaines: pd.DataFrame) -> pd.DataFrame:
    """Des unités aux euros : CA de référence = référence x prix pratiqué cette semaine-là.

    Gains (unités et euros) = observé - référence, mis à 0 pour les semaines en rupture.
    """
    tableau = semaines.copy()
    prix = (tableau["montant_ttc"] / tableau["quantite_vendue"]).where(tableau["quantite_vendue"] > 0,
                                                                     tableau["prix_catalogue"])
    tableau["montant_reference"] = tableau["reference"] * prix
    tableau["gain_quantite"] = (tableau["quantite_vendue"] - tableau["reference"]).where(tableau["est_utilisable"], 0.0)
    tableau["gain_montant"] = (tableau["montant_ttc"] - tableau["montant_reference"]).where(tableau["est_utilisable"], 0.0)
    return tableau


def performance_parc(connexion, code_pharmacie: str, nombre_semaines: int) -> dict:
    """Tous les emplacements de la pharmacie : la page « parc » de la V2.

    - Évolution : observé / référence - 1, semaines en rupture exclues.
    - Global : une semaine-produit sur deux emplacements n'est comptée qu'une fois.
    - Par emplacement : un produit sur deux emplacements la même semaine partage son gain à parts égales.
    - Rentabilité = CA additionnel / (semaines-produit x COUT_SEMAINE_DIFFUSION), une hypothèse.
    """
    debut, fin = periode(connexion, nombre_semaines)
    emplacements = emplacements_de_la_pharmacie(connexion, code_pharmacie)
    semaines = valoriser(semaines_sur_les_emplacements(connexion, code_pharmacie, debut, fin))
    nombre_emplacements = semaines.groupby(["code_produit", "semaine"])["code_emplacement"].transform("size")
    semaines["gain_montant_part"] = semaines["gain_montant"] / nombre_emplacements
    diffusions = diffusions_de_la_periode(connexion, code_pharmacie, debut, fin)

    par_emplacement = []
    for emplacement in emplacements.itertuples():
        sur_place = semaines[semaines["code_emplacement"] == emplacement.code_emplacement]
        utilisables = sur_place[sur_place["est_utilisable"]]
        reference = utilisables["reference"].sum()
        cout = len(sur_place) * COUT_SEMAINE_DIFFUSION
        gain = float(sur_place["gain_montant_part"].sum())
        par_emplacement.append({
            "code_emplacement": emplacement.code_emplacement, "libelle": emplacement.libelle_emplacement,
            "type_emplacement": emplacement.type_emplacement,
            "nombre_diffusions": int((diffusions["code_emplacement"] == emplacement.code_emplacement).sum()),
            "nombre_produits": int(sur_place["code_produit"].nunique()),
            "nombre_semaines_produit": len(sur_place),
            "taux_occupation_pourcent": round(sur_place["semaine"].nunique() / nombre_semaines * 100),
            "montant_ttc": round(float(sur_place["montant_ttc"].sum()), 2),
            "gain_moyen_pourcent": round((utilisables["quantite_vendue"].sum() / reference - 1) * 100, 1)
            if reference > 0 else None,
            "montant_additionnel": round(gain, 2),
            "rentabilite": round(gain / cout, 2) if cout > 0 else None,
        })
    par_emplacement.sort(key=lambda ligne: -ligne["montant_additionnel"])

    uniques = semaines.drop_duplicates(["code_produit", "semaine"])
    utilisables = uniques[uniques["est_utilisable"]]
    montant_observe, montant_reference = float(utilisables["montant_ttc"].sum()), float(utilisables["montant_reference"].sum())
    quantite_observee, quantite_reference = float(utilisables["quantite_vendue"].sum()), float(utilisables["reference"].sum())
    par_produit = utilisables.groupby("code_produit")[["quantite_vendue", "reference"]].sum()
    par_produit = par_produit[par_produit["reference"] > 0]
    indicateurs = {
        "montant_avec_mise_en_avant": round(montant_observe, 2), "montant_reference": round(montant_reference, 2),
        "montant_additionnel": round(montant_observe - montant_reference, 2),
        "evolution_montant_pourcent": round((montant_observe / montant_reference - 1) * 100, 1)
        if montant_reference > 0 else None,
        "quantite_avec_mise_en_avant": int(quantite_observee), "quantite_reference": round(quantite_reference),
        "quantite_additionnelle": round(quantite_observee - quantite_reference),
        "evolution_quantite_pourcent": round((quantite_observee / quantite_reference - 1) * 100, 1)
        if quantite_reference > 0 else None,
        "nombre_produits": len(par_produit),
        "nombre_produits_en_hausse": int((par_produit["quantite_vendue"] > par_produit["reference"]).sum()),
        "nombre_diffusions": len(diffusions),
        "nombre_semaines_rupture_exclues": int((~uniques["est_utilisable"]).sum()),
        "cout_semaine": COUT_SEMAINE_DIFFUSION,
    }

    # Mois par mois : CA additionnel de chaque emplacement (une semaine compte pour le mois de son lundi).
    liste_mois = [str(mois) for mois in pd.period_range(debut, fin, freq="M")]
    mensuel = (semaines.assign(mois=semaines["semaine"].dt.strftime("%Y-%m"))
               .pivot_table(index="mois", columns="code_emplacement", values="gain_montant_part", aggfunc="sum")
               .reindex(index=liste_mois, columns=list(emplacements["code_emplacement"])).fillna(0.0).round(2))
    return {
        "code_pharmacie": code_pharmacie, "debut": debut.date(), "fin": fin.date(), "indicateurs": indicateurs,
        "par_emplacement": par_emplacement,
        "mensuel": [{"mois": mois, "partiel": mois in mois_partiels(debut, fin),
                     "par_emplacement": {code: float(valeur) for code, valeur in ligne.items()}}
                    for mois, ligne in mensuel.iterrows()],
    }




# ---------------------------------------------------------------------------------- pharmacies
def pharmacies(connexion) -> pd.DataFrame:
    """Les pharmacies de la base, la pharmacie test en dernier."""
    return lire(connexion, """
        SELECT code_pharmacie, nom_pharmacie, ville, est_pharmacie_test
        FROM dim_pharmacie
        ORDER BY est_pharmacie_test, code_pharmacie""")


def pharmacie_par_defaut(connexion) -> str:
    """La première pharmacie qui n'est pas la pharmacie test."""
    return str(pharmacies(connexion)["code_pharmacie"].iloc[0])


def pharmacie_existe(connexion, code_pharmacie: str) -> bool:
    return not lire(connexion, "SELECT 1 FROM dim_pharmacie WHERE code_pharmacie = ?", [code_pharmacie]).empty


def nom_de_la_pharmacie(connexion, code_pharmacie: str) -> str:
    """« PH0001 · Pharmacie du Centre (Lyon) », affiché en haut des pages."""
    ligne = lire(connexion, "SELECT nom_pharmacie, ville FROM dim_pharmacie WHERE code_pharmacie = ?",
                 [code_pharmacie]).iloc[0]
    return f"{code_pharmacie} · {ligne['nom_pharmacie']} ({ligne['ville']})"


def noms_des_pharmacies(connexion) -> dict[str, str]:
    """Le nom affiché de toutes les pharmacies, en une seule requête : {code: « PH0001 · Pharmacie… (Lyon) »}."""
    return {ligne.code_pharmacie: f"{ligne.code_pharmacie} · {ligne.nom_pharmacie} ({ligne.ville})"
            for ligne in pharmacies(connexion).itertuples()}


def produit_le_plus_mis_en_avant(connexion, code_pharmacie: str) -> str:
    """Le produit de la pharmacie qui a le plus de diffusions (produit par défaut de la page 1)."""
    return str(produits_de_la_pharmacie(connexion, code_pharmacie, None, 1)["code_produit"].iloc[0])


# ---------------------------------------------------------------------------------- risque de rupture
HORIZONS_RUPTURE = (15, 30, 60)


def risques_rupture_de_la_pharmacie(connexion, code_pharmacie: str) -> dict:
    """Résultat de la simulation de la phase 2 (risque_rupture.py) pour une pharmacie.

    compteurs : les chiffres des tuiles (date du calcul, produits simulés, probables et à surveiller par horizon) ;
    produits  : tous les produits encore en stock, du plus au moins risqué à 15 jours.
    Seuls les produits encore en stock sont pris en compte : ceux déjà en rupture ne sont ni lus ni affichés.
    """
    synthese = lire(connexion, """
        SELECT date_calcul, produits_simules,
               rupture_probable_15j, rupture_probable_30j, rupture_probable_60j,
               a_surveiller_15j, a_surveiller_30j, a_surveiller_60j
        FROM analyse_risque_rupture_synthese
        WHERE code_pharmacie = ?""", [code_pharmacie])
    produits = lire(connexion, """
        SELECT code_produit, libelle, categorie, marque, code_fournisseur, stock_actuel, en_cours_fournisseur,
               demande_moyenne_jour, couverture_jours,
               proba_rupture_15j, proba_rupture_30j, proba_rupture_60j,
               risque_15j, risque_30j, risque_60j,
               proba_sans_commande_15j, proba_sans_commande_30j, proba_sans_commande_60j,
               jour_rupture_median
        FROM analyse_risque_rupture
        WHERE code_pharmacie = ?
        ORDER BY proba_rupture_15j DESC, couverture_jours ASC""", [code_pharmacie])
    compteurs = {} if synthese.empty else synthese.iloc[0].to_dict()
    return {"code_pharmacie": code_pharmacie, "compteurs": compteurs,
            "produits": produits.astype(object).where(produits.notna(), None).to_dict(orient="records")}


def selection_tuile(produits: list[dict], horizon: int, nombre: int) -> list[dict]:
    """Les produits les plus à risque à l'horizon choisi ; à égalité, la plus faible couverture (règle de la V2)."""
    if horizon not in HORIZONS_RUPTURE:
        raise ValueError(f"horizon inconnu : {horizon} (choisir parmi {HORIZONS_RUPTURE})")
    tries = sorted(produits, key=lambda produit: (-produit[f"proba_rupture_{horizon}j"],
                                                 produit["couverture_jours"] if produit["couverture_jours"] is not None
                                                 else float("inf")))
    return tries[:nombre]


# ---------------------------------------------------------------------------------- prévision des ventes
METHODE_MODELE = "modèle"
SEMAINES_HISTORIQUE = 12     # semaines passées affichées avant les 4 semaines prévues


def prevision_des_ventes(connexion, code_pharmacie: str, semaines_historique: int = SEMAINES_HISTORIQUE) -> dict:
    """Résultat de la prévision de la phase 2 (prevision.py) pour une pharmacie, avec l'historique récent.

    evaluation : erreur de chaque méthode par horizon sur les semaines de test ;
    categories : erreur du modèle par catégorie ;
    produits   : pour chaque produit, la demande des dernières semaines, la demande prévue des 4 semaines à venir,
                 le stock et les commandes en cours de la dernière semaine connue.
    Moins de 86 semaines de données : la phase 2 n'a pas pu prévoir, « disponible » vaut False.
    """
    evaluation = lire(connexion, """
        SELECT methode, horizon, mae, wape_pourcent, biais_pourcent, debut_test, fin_test
        FROM analyse_prevision_evaluation
        WHERE code_pharmacie = ?
        ORDER BY methode, horizon""", [code_pharmacie])
    if evaluation.empty:
        return {"code_pharmacie": code_pharmacie, "disponible": False}
    categories = lire(connexion, """
        SELECT categorie, mae, wape_pourcent, biais_pourcent
        FROM analyse_prevision_categories
        WHERE code_pharmacie = ?
        ORDER BY wape_pourcent""", [code_pharmacie])
    previsions = lire(connexion, """
        SELECT code_produit, CAST(horizon AS INTEGER) AS horizon, CAST(semaine_cible AS DATE) AS semaine_cible,
               demande_derniere_semaine, moyenne_4_semaines, demande_prevue
        FROM analyse_prevision_ventes
        WHERE code_pharmacie = ?
        ORDER BY code_produit, horizon""", [code_pharmacie])
    derniere_semaine = pd.Timestamp(previsions["semaine_cible"].min()) - SEMAINE
    premiere_semaine = derniere_semaine - (semaines_historique - 1) * SEMAINE
    historique = lire(connexion, """
        SELECT code_produit, semaine, demande, quantite_vendue, stock_fin, en_cours_fournisseur
        FROM fait_ventes_stock_semaine
        WHERE code_pharmacie = ? AND semaine BETWEEN ? AND ?
        ORDER BY code_produit, semaine""", [code_pharmacie, premiere_semaine.date(), derniere_semaine.date()])
    historique["semaine"] = pd.to_datetime(historique["semaine"])
    identites = lire(connexion, """
        SELECT code_produit, libelle, categorie
        FROM dim_produit
        WHERE code_produit IN (SELECT code_produit FROM analyse_prevision_ventes WHERE code_pharmacie = ?)""",
                     [code_pharmacie]).set_index("code_produit")

    semaines_passees = list(pd.date_range(premiere_semaine, derniere_semaine, freq="7D"))
    demande_passee = (historique.pivot_table(index="code_produit", columns="semaine", values="demande", aggfunc="sum")
                      .reindex(columns=semaines_passees).fillna(0))
    situation = historique[historique["semaine"] == derniere_semaine].set_index("code_produit")

    produits = []
    for code_produit, lignes in previsions.groupby("code_produit"):
        demande_prevue = [arrondi(valeur) for valeur in lignes.sort_values("horizon")["demande_prevue"]]
        total_prevu = round(float(sum(demande_prevue)), 1)
        stock = int(situation.at[code_produit, "stock_fin"]) if code_produit in situation.index else 0
        en_cours = int(situation.at[code_produit, "en_cours_fournisseur"]) if code_produit in situation.index else 0
        produits.append({
            "code_produit": code_produit,
            "libelle": identites.at[code_produit, "libelle"] if code_produit in identites.index else code_produit,
            "categorie": identites.at[code_produit, "categorie"] if code_produit in identites.index else "",
            "demande_derniere_semaine": arrondi(lignes["demande_derniere_semaine"].iloc[0]),
            "moyenne_4_semaines": arrondi(lignes["moyenne_4_semaines"].iloc[0]),
            "demande_passee": [int(valeur) for valeur in demande_passee.loc[code_produit]]
            if code_produit in demande_passee.index else [0] * len(semaines_passees),
            "demande_prevue": demande_prevue,
            "demande_prevue_4_semaines": total_prevu,
            "stock_fin": stock,
            "en_cours_fournisseur": en_cours,
            # Indication simple : ce qui manque pour couvrir la prévision avec le stock et les commandes en cours.
            # Un stock négatif (erreur de saisie) compte pour 0.
            "manque_estime": max(0, round(total_prevu - max(stock, 0) - en_cours)),
        })
    produits.sort(key=lambda produit: (-produit["demande_prevue_4_semaines"], produit["code_produit"]))

    semaines_cibles = sorted(pd.to_datetime(previsions["semaine_cible"].unique()))
    return {
        "code_pharmacie": code_pharmacie, "disponible": True,
        "semaines_passees": [semaine.date() for semaine in semaines_passees],
        "semaines_prevues": [semaine.date() for semaine in semaines_cibles],
        "evaluation": evaluation.astype(object).where(evaluation.notna(), None).to_dict(orient="records"),
        "categories": categories.astype(object).where(categories.notna(), None).to_dict(orient="records"),
        "produits": produits,
    }
