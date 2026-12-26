"""Routes des pages reprises de la V2 : fiche produit, fiche emplacement, parc, prévision, risque de rupture.

Les chiffres viennent des tables de la phase 2, chargées en phase 3.
Fiches et parc : phase3_chargement_affichage/pages_html/calculs.py (le même code que les pages de la phase 3).
Prévision et risque de rupture : api/analyses_v2.py, qui s'appuie aussi sur calculs.py.
Les noms des champs JSON sont en camelCase, comme le reste de l'API.
"""
from __future__ import annotations

from typing import Annotated

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import StringConstraints
from pydantic.alias_generators import to_camel

from pages_html import calculs   # phase 3 : son dossier est ajouté au chemin Python par api/application.py

from . import analyses_v2, requetes_api
from .base import connexion_lecture
from .securite import Utilisateur, exiger_role

routeur = APIRouter(prefix="/api/v1/analyses-v2", tags=["Analyses V2"])
Connexion = Annotated[duckdb.DuckDBPyConnection, Depends(connexion_lecture)]
Lecteur = Annotated[Utilisateur, Depends(exiger_role("lecture"))]

# Formats acceptés : tout le reste est refusé avec le code 422, avant toute requête.
CodePharmacie = Annotated[str, Query(pattern=r"^PH\d{4}$", description="code pharmacie, par exemple PH0001")]
CodeProduit = Annotated[str, Query(pattern=r"^[A-Z0-9]{1,20}$", description="code produit, par exemple PARA0012")]
CodeEmplacement = Annotated[str, Query(pattern=r"^PH\d{4}-(TG|VIT)\d{2}$",
                                       description="code emplacement, par exemple PH0001-TG01")]
NombreSemaines = Annotated[int, Query(alias="semaines", ge=13, le=104, description="nombre de semaines (13 à 104)")]
Texte = Annotated[str | None, StringConstraints(min_length=1, max_length=60)]


def en_camel(valeur):
    """Clés des dictionnaires en camelCase (montant_ttc -> montantTtc), à tous les niveaux.

    Les clés du CA mensuel par emplacement (codes PH0001-TG01) restent telles quelles.
    """
    if isinstance(valeur, dict):
        return {(cle if cle.startswith("PH") else to_camel(cle)): en_camel(element) for cle, element in valeur.items()}
    if isinstance(valeur, list):
        return [en_camel(element) for element in valeur]
    return valeur


def verifier_pharmacie(connexion, code_pharmacie: str) -> None:
    if not requetes_api.pharmacie_existe(connexion, code_pharmacie):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Pharmacie inconnue : {code_pharmacie}.")


def repondre(resultat: dict | list):
    return en_camel(analyses_v2.nettoyer(resultat))


@routeur.get("/produits", summary="Produits d'une pharmacie, les plus mis en avant d'abord (choix de la fiche)")
def produits(_utilisateur: Lecteur, connexion: Connexion, pharmacie: CodePharmacie,
             texte: Annotated[Texte, Query()] = None, nombre: Annotated[int, Query(ge=1, le=100)] = 30):
    verifier_pharmacie(connexion, pharmacie)
    tableau = calculs.produits_de_la_pharmacie(connexion, pharmacie, texte, nombre)
    return repondre(tableau.to_dicts())


@routeur.get("/emplacements", summary="Têtes de gondole et vitrines d'une pharmacie")
def emplacements(_utilisateur: Lecteur, connexion: Connexion, pharmacie: CodePharmacie):
    verifier_pharmacie(connexion, pharmacie)
    return repondre(calculs.emplacements_de_la_pharmacie(connexion, pharmacie).to_dicts())


@routeur.get("/fiche-produit", summary="Fiche produit : ventes par semaine, mises en avant, écart à la référence")
def fiche_produit(_utilisateur: Lecteur, connexion: Connexion, pharmacie: CodePharmacie, produit: CodeProduit,
                  nombre_semaines: NombreSemaines = 52):
    verifier_pharmacie(connexion, pharmacie)
    if not calculs.produit_existe(connexion, pharmacie, produit):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Produit {produit} absent de la pharmacie {pharmacie}.")
    return repondre(calculs.fiche_produit(connexion, pharmacie, produit, nombre_semaines))


@routeur.get("/fiche-emplacement", summary="Fiche d'une tête de gondole ou d'une vitrine")
def fiche_emplacement(_utilisateur: Lecteur, connexion: Connexion, pharmacie: CodePharmacie,
                      emplacement: CodeEmplacement, nombre_semaines: NombreSemaines = 52):
    verifier_pharmacie(connexion, pharmacie)
    if not calculs.emplacement_existe(connexion, pharmacie, emplacement):
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail=f"Emplacement {emplacement} absent de la pharmacie {pharmacie}.")
    return repondre(calculs.fiche_emplacement(connexion, pharmacie, emplacement, nombre_semaines))


@routeur.get("/parc", summary="Parc des têtes de gondole et vitrines : gain, CA additionnel, rentabilité")
def parc(_utilisateur: Lecteur, connexion: Connexion, pharmacie: CodePharmacie, nombre_semaines: NombreSemaines = 52):
    verifier_pharmacie(connexion, pharmacie)
    return repondre(calculs.performance_parc(connexion, pharmacie, nombre_semaines))


@routeur.get("/prevision", summary="Prévision des ventes : qualité des méthodes et demande prévue")
def prevision(_utilisateur: Lecteur, connexion: Connexion, pharmacie: CodePharmacie,
              texte: Annotated[Texte, Query()] = None, nombre: Annotated[int, Query(ge=1, le=500)] = 50):
    verifier_pharmacie(connexion, pharmacie)
    return repondre(analyses_v2.prevision(connexion, pharmacie, texte, nombre))


@routeur.get("/risques-rupture", summary="Risque de rupture à 15, 30 ou 60 jours")
def risques_rupture(_utilisateur: Lecteur, connexion: Connexion, pharmacie: CodePharmacie,
                    horizon: Annotated[int, Query(description="15, 30 ou 60 jours")] = 15,
                    niveau: Annotated[str | None, Query(pattern=r"^(probable|à surveiller|faible)$")] = None,
                    nombre: Annotated[int, Query(ge=1, le=500)] = 50):
    if horizon not in analyses_v2.HORIZONS_RUPTURE:
        raise HTTPException(422, detail="horizon : 15, 30 ou 60 jours.")
    verifier_pharmacie(connexion, pharmacie)
    return repondre(analyses_v2.risques_rupture(connexion, pharmacie, horizon, niveau, nombre))
