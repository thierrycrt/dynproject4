"""Routes de lecture des résultats (rôle « lecture » ou « execution »)."""
from __future__ import annotations

from typing import Annotated

import duckdb
import polars as pl
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import StringConstraints

from affichage import requetes as requetes_tableau      # requêtes du tableau de bord (phase 3)
from affichage.requetes import Filtres

from . import requetes_api, schemas
from .base import connexion_lecture, en_dictionnaires
from .securite import Utilisateur, exiger_role

# Formats acceptés : tout le reste est refusé avec le code 422, avant toute requête.
CodePharmacie = Annotated[str, StringConstraints(pattern=r"^PH\d{4}$")]
Mois = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
Categorie = Annotated[str, StringConstraints(min_length=1, max_length=60)]

routeur = APIRouter(prefix="/api/v1", tags=["Données"])
Connexion = Annotated[duckdb.DuckDBPyConnection, Depends(connexion_lecture)]
Lecteur = Annotated[Utilisateur, Depends(exiger_role("lecture"))]


def construire_filtres(connexion, pharmacies: list[str] | None, mois_debut: str | None, mois_fin: str | None) -> Filtres:
    """Filtres par défaut : toutes les pharmacies réelles, toute la période."""
    tous_les_mois = requetes_tableau.liste_mois(connexion)
    if mois_debut and mois_fin and mois_debut > mois_fin:
        raise HTTPException(422, detail="moisDebut doit être avant moisFin.")
    return Filtres(pharmacies=tuple(pharmacies or requetes_api.pharmacies_reelles(connexion)),
                   mois_debut=mois_debut or tous_les_mois[0], mois_fin=mois_fin or tous_les_mois[-1])


# Paramètres de filtre communs, écrits en camelCase dans l'adresse.
FiltrePharmacies = Annotated[list[CodePharmacie] | None, Query(alias="pharmacies", max_length=100,
                                                               description="codes pharmacie (répéter le paramètre)")]
FiltreMoisDebut = Annotated[Mois | None, Query(alias="moisDebut", description="AAAA-MM")]
FiltreMoisFin = Annotated[Mois | None, Query(alias="moisFin", description="AAAA-MM")]
NumeroPage = Annotated[int, Query(ge=1, le=100_000)]
TaillePage = Annotated[int, Query(alias="taillePage", ge=1, le=500)]


@routeur.get("/pharmacies", response_model=list[schemas.Pharmacie], summary="Liste des pharmacies")
def lister_pharmacies(_utilisateur: Lecteur, connexion: Connexion):
    return en_dictionnaires(requetes_tableau.liste_pharmacies(connexion))


@routeur.get("/produits", response_model=schemas.Page[schemas.Produit], summary="Catalogue, page par page")
def lister_produits(_utilisateur: Lecteur, connexion: Connexion, categorie: Categorie | None = None,
                    page: NumeroPage = 1, taille_page: TaillePage = 100):
    total = requetes_api.compter_produits(connexion, categorie)
    elements = requetes_api.produits(connexion, categorie, (page - 1) * taille_page, taille_page)
    return {"elements": en_dictionnaires(elements), "page": page, "taille_page": taille_page, "total": total}


@routeur.get("/ventes/indicateurs", response_model=schemas.Indicateurs,
             summary="Chiffre d'affaires, marge, tickets, panier moyen")
def indicateurs(_utilisateur: Lecteur, connexion: Connexion, pharmacies: FiltrePharmacies = None,
                mois_debut: FiltreMoisDebut = None, mois_fin: FiltreMoisFin = None):
    valeurs = requetes_tableau.indicateurs(connexion, construire_filtres(connexion, pharmacies, mois_debut, mois_fin))
    # Montants arrondis au centime, taux à 4 décimales.
    return {nom: (round(valeur, 4 if nom == "taux_de_marge" else 2) if isinstance(valeur, float) else valeur)
            for nom, valeur in valeurs.items()}


@routeur.get("/ventes/mensuelles", response_model=list[schemas.VenteMensuelle], summary="Ventes par mois")
def ventes_mensuelles(_utilisateur: Lecteur, connexion: Connexion, pharmacies: FiltrePharmacies = None,
                      mois_debut: FiltreMoisDebut = None, mois_fin: FiltreMoisFin = None):
    filtres = construire_filtres(connexion, pharmacies, mois_debut, mois_fin)
    return en_dictionnaires(requetes_tableau.chiffre_affaires_par_mois(connexion, filtres))


@routeur.get("/ventes/categories", response_model=list[schemas.VenteCategorie], summary="Ventes par catégorie")
def ventes_par_categorie(_utilisateur: Lecteur, connexion: Connexion, pharmacies: FiltrePharmacies = None,
                         mois_debut: FiltreMoisDebut = None, mois_fin: FiltreMoisFin = None):
    filtres = construire_filtres(connexion, pharmacies, mois_debut, mois_fin)
    return en_dictionnaires(requetes_tableau.chiffre_affaires_par_categorie(connexion, filtres))


@routeur.get("/ventes/pharmacies", response_model=list[schemas.VentePharmacie], summary="Ventes par pharmacie")
def ventes_par_pharmacie(_utilisateur: Lecteur, connexion: Connexion, pharmacies: FiltrePharmacies = None,
                         mois_debut: FiltreMoisDebut = None, mois_fin: FiltreMoisFin = None):
    filtres = construire_filtres(connexion, pharmacies, mois_debut, mois_fin)
    return en_dictionnaires(requetes_tableau.comparaison_pharmacies(connexion, filtres))


@routeur.get("/produits/abc/{code_pharmacie}", response_model=schemas.Page[schemas.ProduitAbc],
             summary="Classement ABC des produits d'une pharmacie")
def classement_abc(_utilisateur: Lecteur, connexion: Connexion,
                   code_pharmacie: Annotated[CodePharmacie, Path(alias="code_pharmacie")],
                   classe: Annotated[str | None, Query(pattern=r"^[ABC]$")] = None,
                   page: NumeroPage = 1, taille_page: TaillePage = 100):
    if not requetes_api.pharmacie_existe(connexion, code_pharmacie):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Pharmacie inconnue : {code_pharmacie}.")
    total = requetes_api.compter_abc(connexion, code_pharmacie, classe)
    elements = requetes_api.produits_abc(connexion, code_pharmacie, classe, (page - 1) * taille_page, taille_page)
    return {"elements": en_dictionnaires(elements), "page": page, "taille_page": taille_page, "total": total}


@routeur.get("/saisonnalite", response_model=list[schemas.IndiceSaisonnier],
             summary="Indice saisonnier par catégorie et par mois")
def saisonnalite(_utilisateur: Lecteur, connexion: Connexion, categorie: Categorie | None = None):
    tableau = requetes_tableau.saisonnalite(connexion)
    if categorie:
        tableau = tableau.filter(pl.col("categorie") == categorie)
    return en_dictionnaires(tableau)


@routeur.get("/mises-en-avant/effet", response_model=schemas.EffetMisesEnAvant,
             summary="Effet estimé des têtes de gondole et des vitrines")
def effet_mises_en_avant(_utilisateur: Lecteur, connexion: Connexion):
    return {"par_exposition": en_dictionnaires(requetes_tableau.effet_par_exposition(connexion)),
            "tetes_de_gondole_par_categorie": en_dictionnaires(
                requetes_tableau.effet_tetes_de_gondole_par_categorie(connexion))}


@routeur.get("/achats/unites-gratuites", response_model=list[schemas.UnitesGratuites],
             summary="Unités gratuites obtenues des laboratoires")
def unites_gratuites(_utilisateur: Lecteur, connexion: Connexion,
                     annee: Annotated[int | None, Query(ge=2000, le=2100)] = None):
    tableau = requetes_tableau.unites_gratuites(connexion)
    if annee is not None:
        tableau = tableau.filter(pl.col("annee") == annee)
    return en_dictionnaires(tableau)


@routeur.get("/achats/fournisseurs", response_model=list[schemas.ServiceFournisseur],
             summary="Qualité de service des fournisseurs")
def service_fournisseurs(_utilisateur: Lecteur, connexion: Connexion):
    return en_dictionnaires(requetes_tableau.service_fournisseurs(connexion))


@routeur.get("/stock/mensuel", response_model=list[schemas.StockMensuel], summary="Valeur et couverture du stock")
def stock_mensuel(_utilisateur: Lecteur, connexion: Connexion, pharmacies: FiltrePharmacies = None,
                  mois_debut: FiltreMoisDebut = None, mois_fin: FiltreMoisFin = None):
    filtres = construire_filtres(connexion, pharmacies, mois_debut, mois_fin)
    return en_dictionnaires(requetes_tableau.stock_par_mois(connexion, filtres))


@routeur.get("/qualite", response_model=schemas.Qualite, summary="Résumé qualité de la phase 1")
def qualite(_utilisateur: Lecteur, connexion: Connexion):
    if not {"qualite_par_table", "qualite_par_regle"} <= requetes_tableau.tables_disponibles(connexion):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Résumé qualité absent de la base.")
    return {"par_table": en_dictionnaires(requetes_tableau.qualite_par_table(connexion)),
            "par_regle": en_dictionnaires(requetes_tableau.qualite_par_regle(connexion))}
