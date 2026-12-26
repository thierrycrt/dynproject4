"""Référence « sans mise en avant » de chaque semaine diffusée (méthode de la V2).

Question : combien le produit aurait-il vendu sans tête de gondole ni vitrine ?

Méthode « naïf saisonnier recalé » (pas de modèle d'apprentissage) :

    référence(s) = demande de l'an dernier autour de s (moyenne de s-53, s-52, s-51)
                   x facteur de niveau

    facteur de niveau = demande des 4 semaines avant le bloc de diffusion, cette année
                        / demande des 4 mêmes semaines, l'an dernier

- l'an dernier, même période    -> reprend la saisonnalité ;
- la moyenne sur 3 semaines     -> une semaine à 0 par hasard ne fausse pas tout ;
- le facteur de niveau          -> tient compte de la tendance ;
- la demande, pas les ventes    -> une rupture l'an dernier ne fait pas baisser la référence.
Si l'historique manque (première année) : moyenne des 4 semaines avant le bloc.

Un « bloc » = des semaines diffusées qui se suivent, pour un produit dans une pharmacie
(toutes mises en avant confondues : tête de gondole ou vitrine).

Sortie : analyse_semaines_mises_en_avant, une ligne par pharmacie, produit et semaine :
  statut = « diffusee » (semaine à l'écran) ou « apres » (une des 4 semaines qui suivent un bloc) ;
  reference_sans_mise_en_avant = la référence ci-dessus (semaines diffusées seulement, arrondie à 0,1).
Les autres semaines sont « hors » mise en avant : elles ne sont pas dans la table.
"""
from __future__ import annotations

import datetime as dt

import polars as pl

from .lecture import lire_tableau

SEMAINE = dt.timedelta(weeks=1)
SEMAINES_PAR_AN = 52
SEMAINES_AVANT_REFERENCE = 4      # semaines avant un bloc qui servent à recaler le niveau
SEMAINES_APRES_DIFFUSION = 4      # semaines « après diffusion » colorées dans la fiche produit
COLONNES = {"code_pharmacie": pl.String, "code_produit": pl.String, "semaine": pl.Date, "statut": pl.String,
            "numero_bloc": pl.Int64, "reference_sans_mise_en_avant": pl.Float64}
CLE_PRODUIT = ["code_pharmacie", "code_produit"]


def blocs_consecutifs(semaines) -> list[list[dt.date]]:
    """Regroupe des semaines en blocs de semaines qui se suivent : [[s1, s2], [s7], ...]."""
    blocs: list[list[dt.date]] = []
    for semaine in sorted(semaines):
        if blocs and semaine - blocs[-1][-1] == SEMAINE:
            blocs[-1].append(semaine)
        else:
            blocs.append([semaine])
    return blocs


def demandes_connues(demande: dict[dt.date, float], semaines: list[dt.date]) -> list[float]:
    """La demande de ces semaines, sans celles qui sont absentes de l'historique."""
    return [demande[semaine] for semaine in semaines if semaine in demande]


def reference_du_bloc(demande: dict[dt.date, float], bloc: list[dt.date]) -> list[float]:
    """Référence (en unités) de chaque semaine d'un bloc. demande : {semaine (lundi): unités demandées}."""
    un_an = SEMAINES_PAR_AN * SEMAINE
    semaines_avant = [bloc[0] - rang * SEMAINE for rang in range(1, SEMAINES_AVANT_REFERENCE + 1)]
    somme_avant = sum(demandes_connues(demande, semaines_avant))
    somme_avant_an_dernier = sum(demandes_connues(demande, [semaine - un_an for semaine in semaines_avant]))
    facteur_niveau = somme_avant / somme_avant_an_dernier if somme_avant_an_dernier > 0 else None

    references = []
    for semaine in bloc:
        autour_an_dernier = demandes_connues(demande, [semaine - un_an - SEMAINE, semaine - un_an,
                                                       semaine - un_an + SEMAINE])
        moyenne_an_dernier = sum(autour_an_dernier) / len(autour_an_dernier) if autour_an_dernier else 0
        if facteur_niveau is not None and moyenne_an_dernier > 0:
            references.append(float(moyenne_an_dernier * facteur_niveau))
        else:
            references.append(float(somme_avant / SEMAINES_AVANT_REFERENCE))
    return references


def semaines_mises_en_avant(ventes_semaine: pl.DataFrame, diffusions_semaine: pl.DataFrame) -> pl.DataFrame:
    """Statut et référence des semaines diffusées et des semaines qui suivent.

    ventes_semaine     : code_pharmacie, code_produit, semaine, demande (fait_ventes_stock_semaine)
    diffusions_semaine : code_pharmacie, code_produit, semaine (fait_diffusions_semaine)
    """
    derniere_semaine = ventes_semaine["semaine"].max()
    diffusees = diffusions_semaine.select(*CLE_PRODUIT, "semaine").unique().sort(*CLE_PRODUIT, "semaine")
    demandes = ventes_semaine.join(diffusees, on=CLE_PRODUIT, how="semi")
    demande_par_produit = {cle: dict(zip(groupe["semaine"], groupe["demande"]))
                           for cle, groupe in demandes.group_by(CLE_PRODUIT)}

    lignes = []
    for (code_pharmacie, code_produit), groupe in diffusees.group_by(CLE_PRODUIT, maintain_order=True):
        demande = demande_par_produit.get((code_pharmacie, code_produit))
        if demande is None:
            continue
        semaines_diffusees = set(groupe["semaine"])
        for numero_bloc, bloc in enumerate(blocs_consecutifs(semaines_diffusees), start=1):
            for semaine, reference in zip(bloc, reference_du_bloc(demande, bloc)):
                lignes.append((code_pharmacie, code_produit, semaine, "diffusee", numero_bloc, round(reference, 1)))
            # Les semaines qui suivent le bloc, si elles ne sont pas elles-mêmes diffusées.
            for rang in range(1, SEMAINES_APRES_DIFFUSION + 1):
                semaine_apres = bloc[-1] + rang * SEMAINE
                if semaine_apres not in semaines_diffusees and semaine_apres <= derniere_semaine:
                    lignes.append((code_pharmacie, code_produit, semaine_apres, "apres", numero_bloc, None))
    resultat = pl.DataFrame(lignes, schema=COLONNES, orient="row")
    # Une semaine « après » un bloc peut aussi suivre un autre bloc : on la garde une fois.
    return (resultat.unique([*CLE_PRODUIT, "semaine"], keep="first", maintain_order=True)
            .sort(*CLE_PRODUIT, "semaine"))


# Seuls les produits mis en avant sont lus. La dernière semaine est la même pour tous les produits.
REQUETE_VENTES = """
    SELECT ventes.code_pharmacie, ventes.code_produit, ventes.semaine, ventes.demande
    FROM fait_ventes_stock_semaine AS ventes
    WHERE ventes.code_pharmacie = $code_pharmacie
      AND ventes.code_produit IN (SELECT code_produit FROM fait_diffusions_semaine
                                  WHERE code_pharmacie = $code_pharmacie)
    ORDER BY ventes.code_produit, ventes.semaine
"""
REQUETE_DIFFUSIONS = """
    SELECT DISTINCT code_pharmacie, code_produit, semaine
    FROM fait_diffusions_semaine
    WHERE code_pharmacie = $code_pharmacie
    ORDER BY code_produit, semaine
"""

# Table produite : colonnes et types.
TABLES_PRODUITES = {
    "analyse_semaines_mises_en_avant": {
        "code_pharmacie": "VARCHAR", "code_produit": "VARCHAR", "semaine": "DATE", "statut": "VARCHAR",
        "numero_bloc": "BIGINT", "reference_sans_mise_en_avant": "DOUBLE"},
}


def calculer(connexion, code_pharmacie: str) -> dict[str, pl.DataFrame]:
    """Semaines mises en avant d'une pharmacie, et leur référence : {nom de table: lignes}."""
    ventes_semaine = lire_tableau(connexion, REQUETE_VENTES, {"code_pharmacie": code_pharmacie})
    diffusions_semaine = lire_tableau(connexion, REQUETE_DIFFUSIONS, {"code_pharmacie": code_pharmacie})
    if ventes_semaine.is_empty():
        return {}
    return {"analyse_semaines_mises_en_avant": semaines_mises_en_avant(ventes_semaine, diffusions_semaine)}
