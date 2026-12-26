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

import datetime as dt

import polars as pl

from affichage.tableaux import lire

SEMAINE = dt.timedelta(weeks=1)
# Hypothèse de la V2 : aucun coût d'écran dans les données. Coût d'une semaine de diffusion d'UN produit
# sur UN emplacement, en euros. Sert uniquement à la rentabilité = CA additionnel / coût.
COUT_SEMAINE_DIFFUSION = 100.0
LIBELLES_TYPES = {"TETE_DE_GONDOLE": "Tête de gondole", "VITRINE": "Vitrine"}


def pourcentage_ecart(observe: float, reference: float) -> int | None:
    """observé / référence - 1, en % arrondi ; None si la référence est nulle."""
    return round((observe / reference - 1) * 100) if reference and reference > 0 else None


def arrondi(valeur, decimales: int = 1):
    return None if valeur is None else round(float(valeur), decimales)


# ---------------------------------------------------------------------------------- période
def periode(connexion, nombre_semaines: int) -> tuple[dt.date, dt.date]:
    """Les nombre_semaines dernières semaines complètes : (premier lundi, dernier lundi)."""
    fin = lire(connexion, "SELECT MAX(semaine) AS fin FROM fait_ventes_stock_semaine")["fin"][0]
    return fin - (nombre_semaines - 1) * SEMAINE, fin


def nom_du_mois(jour: dt.date) -> str:
    """2025-03-17 -> « 2025-03 »."""
    return jour.strftime("%Y-%m")


def mois_partiels(debut: dt.date, fin: dt.date) -> list[str]:
    """Mois de début et de fin coupés par la période (une semaine compte pour le mois de son lundi)."""
    partiels = []
    if nom_du_mois(debut - SEMAINE) == nom_du_mois(debut):
        partiels.append(nom_du_mois(debut))
    if nom_du_mois(fin + SEMAINE) == nom_du_mois(fin):
        partiels.append(nom_du_mois(fin))
    return partiels


# ---------------------------------------------------------------------------------- choix
def produits_de_la_pharmacie(connexion, code_pharmacie: str, texte: str | None, nombre: int) -> pl.DataFrame:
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


def avec_type_en_francais(tableau: pl.DataFrame) -> pl.DataFrame:
    """Remplace TETE_DE_GONDOLE par « Tête de gondole », VITRINE par « Vitrine »."""
    return tableau.with_columns(pl.col("type_emplacement").replace_strict(LIBELLES_TYPES, default=None,
                                                                          return_dtype=pl.String))


def emplacements_de_la_pharmacie(connexion, code_pharmacie: str) -> pl.DataFrame:
    return avec_type_en_francais(lire(connexion, """
        SELECT emplacements.code_emplacement, emplacements.type_emplacement, emplacements.libelle_emplacement,
               COUNT(diffusions.code_diffusion) AS nombre_diffusions
        FROM dim_emplacement AS emplacements
        LEFT JOIN fait_diffusions AS diffusions ON diffusions.code_emplacement = emplacements.code_emplacement
        WHERE emplacements.code_pharmacie = ?
        GROUP BY ALL ORDER BY emplacements.code_emplacement""", [code_pharmacie]))


def produit_existe(connexion, code_pharmacie: str, code_produit: str) -> bool:
    return not lire(connexion, "SELECT 1 FROM dim_assortiment WHERE code_pharmacie = ? AND code_produit = ?",
                    [code_pharmacie, code_produit]).is_empty()


def emplacement_existe(connexion, code_pharmacie: str, code_emplacement: str) -> bool:
    return not lire(connexion, "SELECT 1 FROM dim_emplacement WHERE code_pharmacie = ? AND code_emplacement = ?",
                    [code_pharmacie, code_emplacement]).is_empty()


# ---------------------------------------------------------------------------------- semaines
def semaines_des_produits(connexion, code_pharmacie: str, debut, fin, codes_produits: list[str] | None = None) -> pl.DataFrame:
    """Une ligne par produit et par semaine de la période : ventes, rupture, statut et référence."""
    return lire(connexion, """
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
                [code_pharmacie, debut, fin, codes_produits, codes_produits])


def blocs_de_semaines(semaines) -> list[list[dt.date]]:
    """Semaines qui se suivent, regroupées : [[s1, s2], [s7]]."""
    blocs: list[list[dt.date]] = []
    for semaine in sorted(semaines):
        if blocs and semaine - blocs[-1][-1] == SEMAINE:
            blocs[-1].append(semaine)
        else:
            blocs.append([semaine])
    return blocs


def diffusions_de_la_periode(connexion, code_pharmacie: str, debut, fin, code_produit: str | None = None,
                             code_emplacement: str | None = None) -> pl.DataFrame:
    """Diffusions qui commencent dans la période, avec leur emplacement et leur campagne."""
    return avec_type_en_francais(lire(connexion, """
        SELECT diffusions.code_diffusion, diffusions.code_produit, produits.libelle, diffusions.code_emplacement,
               diffusions.type_emplacement, emplacements.libelle_emplacement, diffusions.code_campagne,
               diffusions.date_debut, diffusions.date_fin, diffusions.nombre_semaines
        FROM fait_diffusions AS diffusions
        JOIN dim_emplacement AS emplacements ON emplacements.code_emplacement = diffusions.code_emplacement
        JOIN dim_produit AS produits ON produits.code_produit = diffusions.code_produit
        WHERE diffusions.code_pharmacie = ? AND diffusions.date_debut BETWEEN ? AND ?
          AND (? IS NULL OR diffusions.code_produit = ?) AND (? IS NULL OR diffusions.code_emplacement = ?)
        ORDER BY diffusions.date_debut, diffusions.code_produit""",
                                      [code_pharmacie, debut, fin, code_produit, code_produit,
                                       code_emplacement, code_emplacement]))


def somme_des_connues(valeurs) -> float:
    """Somme des valeurs, sans les cases vides."""
    return float(sum(valeur for valeur in valeurs if valeur is not None))


def chiffres_des_diffusions(diffusions: pl.DataFrame, semaines: pl.DataFrame) -> list[dict]:
    """Pour chaque diffusion : ventes de ses semaines (dans la période), référence, écart, rupture."""
    par_cle = {(semaine["code_produit"], semaine["semaine"]): semaine for semaine in semaines.iter_rows(named=True)}
    lignes = []
    for diffusion in diffusions.iter_rows(named=True):
        cles = [(diffusion["code_produit"], diffusion["date_debut"] + rang * SEMAINE)
                for rang in range(diffusion["nombre_semaines"])]
        ses_semaines = [par_cle[cle] for cle in cles if cle in par_cle]
        vendu = sum(semaine["quantite_vendue"] for semaine in ses_semaines)
        reference = somme_des_connues(semaine["reference"] for semaine in ses_semaines)
        lignes.append({
            "code_diffusion": diffusion["code_diffusion"], "code_produit": diffusion["code_produit"],
            "libelle": diffusion["libelle"], "code_emplacement": diffusion["code_emplacement"],
            "emplacement": diffusion["libelle_emplacement"], "type_emplacement": diffusion["type_emplacement"],
            "campagne": diffusion["code_campagne"],
            "date_debut": diffusion["date_debut"], "date_fin": diffusion["date_fin"],
            "nombre_semaines": diffusion["nombre_semaines"],
            "quantite_vendue": int(vendu),
            "montant_ttc": round(somme_des_connues(semaine["montant_ttc"] for semaine in ses_semaines), 2),
            "reference": round(reference, 1) if reference > 0 else None,
            "ecart_pourcent": pourcentage_ecart(vendu, reference),
            "rupture": any(semaine["est_en_rupture"] for semaine in ses_semaines),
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
                    [code_pharmacie, code_produit]).row(0, named=True)
    semaines = semaines_des_produits(connexion, code_pharmacie, debut, fin, [code_produit])
    diffusions = diffusions_de_la_periode(connexion, code_pharmacie, debut, fin, code_produit=code_produit)
    liste_diffusions = chiffres_des_diffusions(diffusions, semaines)

    # Bandes : blocs de semaines diffusées dans la période, avec leur écart à la référence.
    diffusees = semaines.filter(pl.col("statut") == "diffusee")
    bandes = []
    for bloc in blocs_de_semaines(diffusees["semaine"]):
        du_bloc = diffusees.filter(pl.col("semaine").is_between(bloc[0], bloc[-1]))
        bandes.append({"debut": bloc[0], "fin": bloc[-1],
                       "ecart_pourcent": pourcentage_ecart(du_bloc["quantite_vendue"].sum(), du_bloc["reference"].sum())})

    # Indicateurs (comme la V2 ; sans promo, la V3 n'en a pas).
    utilisables = diffusees.filter(~pl.col("est_en_rupture"))
    # Une moyenne sans aucune semaine vaut None.
    moyenne_diffusion = diffusees["quantite_vendue"].mean()
    moyenne_hors = semaines.filter(pl.col("statut") == "hors")["quantite_vendue"].mean()
    types = [diffusion["type_emplacement"] for diffusion in liste_diffusions]
    indicateurs = {
        "quantite_vendue": int(semaines["quantite_vendue"].sum()),
        "montant_ttc": round(semaines["montant_ttc"].sum(), 2),
        "nombre_diffusions": len(liste_diffusions),
        "nombre_diffusions_tete_de_gondole": types.count("Tête de gondole"),
        "nombre_diffusions_vitrine": types.count("Vitrine"),
        "nombre_semaines_diffusion": len(diffusees),
        "montant_pendant_diffusion": round(diffusees["montant_ttc"].sum(), 2),
        "moyenne_semaine_diffusion": arrondi(moyenne_diffusion),
        "moyenne_semaine_hors_diffusion": arrondi(moyenne_hors),
        "ecart_brut_pourcent": (pourcentage_ecart(moyenne_diffusion, moyenne_hors)
                                if moyenne_diffusion is not None and moyenne_hors is not None else None),
        "ecart_reference_pourcent": pourcentage_ecart(utilisables["quantite_vendue"].sum(), utilisables["reference"].sum()),
        "nombre_semaines_diffusion_en_rupture": len(diffusees) - len(utilisables),
        "nombre_semaines_rupture": semaines["est_en_rupture"].sum(),
        "ventes_perdues": int(semaines["ventes_perdues"].sum()),
    }

    # Mois par mois : ventes des semaines diffusées et des autres semaines.
    partiels = mois_partiels(debut, fin)
    mois = []
    # Les semaines sont déjà triées : les mois sortent dans l'ordre.
    for (nom_mois,), groupe in semaines.group_by(pl.col("semaine").dt.strftime("%Y-%m"), maintain_order=True):
        diffusees_du_mois = groupe.filter(pl.col("statut") == "diffusee")
        mois.append({"mois": nom_mois, "nombre_semaines": len(groupe), "nombre_semaines_diffusion": len(diffusees_du_mois),
                     "quantite_totale": int(groupe["quantite_vendue"].sum()),
                     "quantite_avec_diffusion": int(diffusees_du_mois["quantite_vendue"].sum()),
                     "montant_ttc": round(groupe["montant_ttc"].sum(), 2), "partiel": nom_mois in partiels})

    return {
        "code_pharmacie": code_pharmacie, "debut": debut, "fin": fin,
        "produit": {"code_produit": identite["code_produit"], "libelle": identite["libelle"],
                    "categorie": identite["categorie"], "marque": identite["marque"],
                    "code_fournisseur": identite["code_fournisseur"],
                    "prix_vente_ttc": arrondi(identite["prix_vente_ttc"], 2)},
        "indicateurs": indicateurs,
        "semaines": [{"semaine": ligne["semaine"], "quantite_vendue": int(ligne["quantite_vendue"]),
                      "montant_ttc": arrondi(ligne["montant_ttc"], 2), "statut": ligne["statut"],
                      "reference": arrondi(ligne["reference"]), "rupture": ligne["est_en_rupture"],
                      "ventes_perdues": int(ligne["ventes_perdues"])} for ligne in semaines.iter_rows(named=True)],
        "bandes": bandes, "mois": mois, "diffusions": liste_diffusions,
    }


# ---------------------------------------------------------------------------------- emplacements et parc
def semaines_sur_les_emplacements(connexion, code_pharmacie: str, debut, fin) -> pl.DataFrame:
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
                   [code_pharmacie, debut, fin, code_pharmacie, debut, fin, code_pharmacie, code_pharmacie, fin])
    return tableau.with_columns((~pl.col("est_en_rupture")).alias("est_utilisable"))


def indicateurs_emplacement(semaines: pl.DataFrame, nombre_diffusions: int, nombre_semaines_periode: int) -> dict:
    utilisables = semaines.filter(pl.col("est_utilisable"))
    reference = utilisables["reference"].sum()
    attendu = semaines["moyenne_hors"].sum()
    vendu = semaines["quantite_vendue"].sum()
    occupees = semaines["semaine"].n_unique()
    produits_par_semaine = semaines.group_by("semaine").len()["len"]
    return {
        "nombre_produits": semaines["code_produit"].n_unique(),
        "nombre_diffusions": nombre_diffusions,
        "nombre_semaines_occupees": occupees,
        "taux_occupation_pourcent": round(occupees / nombre_semaines_periode * 100),
        "nombre_semaines_produit": len(semaines),
        "quantite_vendue": int(vendu),
        "montant_ttc": round(semaines["montant_ttc"].sum(), 2),
        "ecart_brut_pourcent": pourcentage_ecart(vendu, attendu),
        "ecart_reference_pourcent": pourcentage_ecart(utilisables["quantite_vendue"].sum(), reference),
        "gain_estime_unites": int(round(utilisables["quantite_vendue"].sum() - reference)) if reference > 0 else None,
        "nombre_semaines_rupture": semaines["est_en_rupture"].sum(),
        "ventes_perdues": int(semaines["ventes_perdues"].sum()),
        "produits_maximum_meme_semaine": produits_par_semaine.max() if len(semaines) else 0,
    }


def fiche_emplacement(connexion, code_pharmacie: str, code_emplacement: str, nombre_semaines: int) -> dict:
    """Tout ce qu'affiche la fiche emplacement de la V2 : produits passés sur l'emplacement et leurs ventes."""
    debut, fin = periode(connexion, nombre_semaines)
    emplacement = lire(connexion, "SELECT * FROM dim_emplacement WHERE code_emplacement = ?",
                       [code_emplacement]).row(0, named=True)
    toutes = semaines_sur_les_emplacements(connexion, code_pharmacie, debut, fin)
    semaines = toutes.filter(pl.col("code_emplacement") == code_emplacement)
    diffusions = diffusions_de_la_periode(connexion, code_pharmacie, debut, fin, code_emplacement=code_emplacement)

    # Par produit.
    libelles = dict(diffusions.select("code_produit", "libelle").iter_rows())
    par_produit = []
    for (code_produit,), groupe in semaines.sort("code_produit").group_by("code_produit", maintain_order=True):
        utilisables = groupe.filter(pl.col("est_utilisable"))
        par_produit.append({
            "code_produit": code_produit,
            "libelle": libelles.get(code_produit, code_produit),
            "nombre_diffusions": groupe["code_diffusion"].n_unique(), "nombre_semaines": len(groupe),
            "quantite_vendue": int(groupe["quantite_vendue"].sum()),
            "montant_ttc": round(groupe["montant_ttc"].sum(), 2),
            "reference": round(groupe["reference"].sum(), 1),
            "ecart_reference_pourcent": pourcentage_ecart(utilisables["quantite_vendue"].sum(),
                                                          utilisables["reference"].sum()),
            "moyenne_hors_diffusion": arrondi(groupe["moyenne_hors"][0]),
            "ecart_brut_pourcent": pourcentage_ecart(groupe["quantite_vendue"].sum(), groupe["moyenne_hors"].sum()),
            "nombre_semaines_rupture": groupe["est_en_rupture"].sum(),
            "ventes_perdues": int(groupe["ventes_perdues"].sum()),
        })
    par_produit.sort(key=lambda ligne: -ligne["quantite_vendue"])
    ordre_produits = {ligne["code_produit"]: rang for rang, ligne in enumerate(par_produit)}

    # Semaine par semaine (occupation) : ventes et référence de tous les produits présents.
    presents_par_semaine = {semaine: groupe for (semaine,), groupe in semaines.group_by("semaine")}
    occupation = []
    for rang in range(nombre_semaines):
        semaine = debut + rang * SEMAINE
        presents = presents_par_semaine.get(semaine)
        if presents is None:
            occupation.append({"semaine": semaine, "quantite_vendue": None, "reference": None, "produits": []})
            continue
        # Les produits présents cette semaine, dans l'ordre du tableau par produit (couleurs).
        tries = sorted(presents.iter_rows(named=True), key=lambda produit: ordre_produits[produit["code_produit"]])
        occupation.append({
            "semaine": semaine, "quantite_vendue": int(presents["quantite_vendue"].sum()),
            "reference": arrondi(presents["reference"].sum()),
            "produits": [{"code_produit": produit["code_produit"], "quantite_vendue": int(produit["quantite_vendue"]),
                          "rupture": produit["est_en_rupture"]} for produit in tries]})

    # Table des diffusions, et « le produit était-il aussi sur un autre emplacement la même semaine ? »
    semaines_produits = semaines_des_produits(connexion, code_pharmacie, debut, fin,
                                              sorted(set(diffusions["code_produit"])) or None)
    liste_diffusions = chiffres_des_diffusions(diffusions, semaines_produits) if len(diffusions) else []
    ailleurs = set(toutes.filter(pl.col("code_emplacement") != code_emplacement)
                   .select("code_produit", "semaine").iter_rows())
    for diffusion in liste_diffusions:
        diffusion["aussi_ailleurs"] = any(
            (diffusion["code_produit"], diffusion["date_debut"] + rang * SEMAINE) in ailleurs
            for rang in range(diffusion["nombre_semaines"]))

    return {
        "code_pharmacie": code_pharmacie, "debut": debut, "fin": fin,
        "emplacement": {"code_emplacement": code_emplacement, "libelle": emplacement["libelle_emplacement"],
                        "type_emplacement": LIBELLES_TYPES.get(emplacement["type_emplacement"])},
        "indicateurs": indicateurs_emplacement(semaines, len(diffusions), nombre_semaines),
        "par_produit": par_produit,
        "semaines": occupation,
        "diffusions": liste_diffusions,
    }


def valoriser(semaines: pl.DataFrame) -> pl.DataFrame:
    """Des unités aux euros : CA de référence = référence x prix pratiqué cette semaine-là.

    Gains (unités et euros) = observé - référence, mis à 0 pour les semaines en rupture.
    """
    est_utilisable = pl.col("est_utilisable")
    prix = (pl.when(pl.col("quantite_vendue") > 0).then(pl.col("montant_ttc") / pl.col("quantite_vendue"))
            .otherwise(pl.col("prix_catalogue")))
    return semaines.with_columns((pl.col("reference") * prix).alias("montant_reference")).with_columns(
        pl.when(est_utilisable).then(pl.col("quantite_vendue") - pl.col("reference")).otherwise(0.0)
        .alias("gain_quantite"),
        pl.when(est_utilisable).then(pl.col("montant_ttc") - pl.col("montant_reference")).otherwise(0.0)
        .alias("gain_montant"))


def performance_parc(connexion, code_pharmacie: str, nombre_semaines: int) -> dict:
    """Tous les emplacements de la pharmacie : la page « parc » de la V2.

    - Évolution : observé / référence - 1, semaines en rupture exclues.
    - Global : une semaine-produit sur deux emplacements n'est comptée qu'une fois.
    - Par emplacement : un produit sur deux emplacements la même semaine partage son gain à parts égales.
    - Rentabilité = CA additionnel / (semaines-produit x COUT_SEMAINE_DIFFUSION), une hypothèse.
    """
    debut, fin = periode(connexion, nombre_semaines)
    emplacements = emplacements_de_la_pharmacie(connexion, code_pharmacie)
    nombre_emplacements = pl.len().over("code_produit", "semaine")
    semaines = valoriser(semaines_sur_les_emplacements(connexion, code_pharmacie, debut, fin)).with_columns(
        (pl.col("gain_montant") / nombre_emplacements).alias("gain_montant_part"))
    diffusions = diffusions_de_la_periode(connexion, code_pharmacie, debut, fin)

    par_emplacement = []
    for emplacement in emplacements.iter_rows(named=True):
        code_emplacement = emplacement["code_emplacement"]
        sur_place = semaines.filter(pl.col("code_emplacement") == code_emplacement)
        utilisables = sur_place.filter(pl.col("est_utilisable"))
        reference = utilisables["reference"].sum()
        cout = len(sur_place) * COUT_SEMAINE_DIFFUSION
        gain = sur_place["gain_montant_part"].sum()
        par_emplacement.append({
            "code_emplacement": code_emplacement, "libelle": emplacement["libelle_emplacement"],
            "type_emplacement": emplacement["type_emplacement"],
            "nombre_diffusions": len(diffusions.filter(pl.col("code_emplacement") == code_emplacement)),
            "nombre_produits": sur_place["code_produit"].n_unique(),
            "nombre_semaines_produit": len(sur_place),
            "taux_occupation_pourcent": round(sur_place["semaine"].n_unique() / nombre_semaines * 100),
            "montant_ttc": round(sur_place["montant_ttc"].sum(), 2),
            "gain_moyen_pourcent": round((utilisables["quantite_vendue"].sum() / reference - 1) * 100, 1)
            if reference > 0 else None,
            "montant_additionnel": round(gain, 2),
            "rentabilite": round(gain / cout, 2) if cout > 0 else None,
        })
    par_emplacement.sort(key=lambda ligne: -ligne["montant_additionnel"])

    uniques = semaines.unique(["code_produit", "semaine"], keep="first", maintain_order=True)
    utilisables = uniques.filter(pl.col("est_utilisable"))
    montant_observe, montant_reference = utilisables["montant_ttc"].sum(), utilisables["montant_reference"].sum()
    quantite_observee, quantite_reference = utilisables["quantite_vendue"].sum(), utilisables["reference"].sum()
    par_produit = (utilisables.group_by("code_produit").agg(pl.col("quantite_vendue", "reference").sum())
                   .filter(pl.col("reference") > 0))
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
        "nombre_produits_en_hausse": len(par_produit.filter(pl.col("quantite_vendue") > pl.col("reference"))),
        "nombre_diffusions": len(diffusions),
        "nombre_semaines_rupture_exclues": len(uniques) - len(utilisables),
        "cout_semaine": COUT_SEMAINE_DIFFUSION,
    }

    # Mois par mois : CA additionnel de chaque emplacement (une semaine compte pour le mois de son lundi).
    liste_mois = pl.date_range(debut.replace(day=1), fin, interval="1mo", eager=True).dt.strftime("%Y-%m")
    gains = {(mois, code): gain for mois, code, gain in
             semaines.group_by(pl.col("semaine").dt.strftime("%Y-%m"), "code_emplacement")
             .agg(pl.col("gain_montant_part").sum()).iter_rows()}
    partiels = mois_partiels(debut, fin)
    return {
        "code_pharmacie": code_pharmacie, "debut": debut, "fin": fin, "indicateurs": indicateurs,
        "par_emplacement": par_emplacement,
        # Un mois sans mise en avant sur un emplacement : gain de 0.
        "mensuel": [{"mois": mois, "partiel": mois in partiels,
                     "par_emplacement": {code: round(gains.get((mois, code), 0.0), 2)
                                         for code in emplacements["code_emplacement"]}}
                    for mois in liste_mois],
    }




# ---------------------------------------------------------------------------------- pharmacies
def pharmacies(connexion) -> pl.DataFrame:
    """Les pharmacies de la base, la pharmacie test en dernier."""
    return lire(connexion, """
        SELECT code_pharmacie, nom_pharmacie, ville, est_pharmacie_test
        FROM dim_pharmacie
        ORDER BY est_pharmacie_test, code_pharmacie""")


def pharmacie_par_defaut(connexion) -> str:
    """La première pharmacie qui n'est pas la pharmacie test."""
    return pharmacies(connexion)["code_pharmacie"][0]


def pharmacie_existe(connexion, code_pharmacie: str) -> bool:
    return not lire(connexion, "SELECT 1 FROM dim_pharmacie WHERE code_pharmacie = ?", [code_pharmacie]).is_empty()


def nom_de_la_pharmacie(connexion, code_pharmacie: str) -> str:
    """« PH0001 · Pharmacie du Centre (Lyon) », affiché en haut des pages."""
    ligne = lire(connexion, "SELECT nom_pharmacie, ville FROM dim_pharmacie WHERE code_pharmacie = ?",
                 [code_pharmacie]).row(0, named=True)
    return f"{code_pharmacie} · {ligne['nom_pharmacie']} ({ligne['ville']})"


def noms_des_pharmacies(connexion) -> dict[str, str]:
    """Le nom affiché de toutes les pharmacies, en une seule requête : {code: « PH0001 · Pharmacie… (Lyon) »}."""
    return {ligne["code_pharmacie"]: f"{ligne['code_pharmacie']} · {ligne['nom_pharmacie']} ({ligne['ville']})"
            for ligne in pharmacies(connexion).iter_rows(named=True)}


def produit_le_plus_mis_en_avant(connexion, code_pharmacie: str) -> str:
    """Le produit de la pharmacie qui a le plus de diffusions (produit par défaut de la page 1)."""
    return produits_de_la_pharmacie(connexion, code_pharmacie, None, 1)["code_produit"][0]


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
    compteurs = {} if synthese.is_empty() else synthese.row(0, named=True)
    return {"code_pharmacie": code_pharmacie, "compteurs": compteurs, "produits": produits.to_dicts()}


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
    if evaluation.is_empty():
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
    derniere_semaine = previsions["semaine_cible"].min() - SEMAINE
    premiere_semaine = derniere_semaine - (semaines_historique - 1) * SEMAINE
    historique = lire(connexion, """
        SELECT code_produit, semaine, demande, quantite_vendue, stock_fin, en_cours_fournisseur
        FROM fait_ventes_stock_semaine
        WHERE code_pharmacie = ? AND semaine BETWEEN ? AND ?
        ORDER BY code_produit, semaine""", [code_pharmacie, premiere_semaine, derniere_semaine])
    identites = lire(connexion, """
        SELECT code_produit, libelle, categorie
        FROM dim_produit
        WHERE code_produit IN (SELECT code_produit FROM analyse_prevision_ventes WHERE code_pharmacie = ?)""",
                     [code_pharmacie])

    # Dictionnaires de recherche : bien plus rapides qu'un filtre du tableau pour chaque produit.
    semaines_passees = [premiere_semaine + rang * SEMAINE for rang in range(semaines_historique)]
    demande_passee = {(ligne["code_produit"], ligne["semaine"]): ligne["demande"] for ligne in historique.iter_rows(named=True)}
    situation = {ligne["code_produit"]: ligne
                 for ligne in historique.filter(pl.col("semaine") == derniere_semaine).iter_rows(named=True)}
    identite_par_produit = {ligne["code_produit"]: ligne for ligne in identites.iter_rows(named=True)}

    produits = []
    # La requête trie déjà les prévisions par produit puis par horizon.
    for (code_produit,), lignes in previsions.group_by("code_produit", maintain_order=True):
        demande_prevue = [arrondi(valeur) for valeur in lignes["demande_prevue"]]
        total_prevu = round(float(sum(demande_prevue)), 1)
        stock = int(situation[code_produit]["stock_fin"]) if code_produit in situation else 0
        en_cours = int(situation[code_produit]["en_cours_fournisseur"]) if code_produit in situation else 0
        identite = identite_par_produit.get(code_produit, {"libelle": code_produit, "categorie": ""})
        produits.append({
            "code_produit": code_produit,
            "libelle": identite["libelle"],
            "categorie": identite["categorie"],
            "demande_derniere_semaine": arrondi(lignes["demande_derniere_semaine"][0]),
            "moyenne_4_semaines": arrondi(lignes["moyenne_4_semaines"][0]),
            "demande_passee": [int(demande_passee.get((code_produit, semaine), 0)) for semaine in semaines_passees],
            "demande_prevue": demande_prevue,
            "demande_prevue_4_semaines": total_prevu,
            "stock_fin": stock,
            "en_cours_fournisseur": en_cours,
            # Indication simple : ce qui manque pour couvrir la prévision avec le stock et les commandes en cours.
            # Un stock négatif (erreur de saisie) compte pour 0.
            "manque_estime": max(0, round(total_prevu - max(stock, 0) - en_cours)),
        })
    produits.sort(key=lambda produit: (-produit["demande_prevue_4_semaines"], produit["code_produit"]))

    return {
        "code_pharmacie": code_pharmacie, "disponible": True,
        "semaines_passees": semaines_passees,
        "semaines_prevues": sorted(set(previsions["semaine_cible"])),
        "evaluation": evaluation.to_dicts(),
        "categories": categories.to_dicts(),
        "produits": produits,
    }
