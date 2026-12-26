"""Requêtes propres à l'API (les autres viennent du tableau de bord : phase3_chargement_affichage/affichage/requetes.py).

Toutes les valeurs reçues passent en paramètres (?), jamais collées dans le texte SQL.
"""
from __future__ import annotations

import polars as pl

# Module de la phase 3. Son dossier est ajouté au chemin Python par api/application.py.
from affichage.tableaux import lire


def compter_produits(connexion, categorie: str | None) -> int:
    return int(lire(connexion, """
        SELECT COUNT(*) AS total FROM dim_produit WHERE ? IS NULL OR categorie = ?""",
                    [categorie, categorie])["total"][0])


def produits(connexion, categorie: str | None, decalage: int, taille_page: int) -> pl.DataFrame:
    return lire(connexion, """
        SELECT code_produit, code_ean13, libelle, marque, categorie, prix_public_conseille_ttc
        FROM dim_produit
        WHERE ? IS NULL OR categorie = ?
        ORDER BY code_produit
        LIMIT ? OFFSET ?""", [categorie, categorie, taille_page, decalage])


def pharmacie_existe(connexion, code_pharmacie: str) -> bool:
    return not lire(connexion, "SELECT 1 FROM dim_pharmacie WHERE code_pharmacie = ?", [code_pharmacie]).is_empty()


def compter_abc(connexion, code_pharmacie: str, classe: str | None) -> int:
    return int(lire(connexion, """
        SELECT COUNT(*) AS total FROM analyse_abc_produits
        WHERE code_pharmacie = ? AND (? IS NULL OR classe_abc = ?)""",
                    [code_pharmacie, classe, classe])["total"][0])


def produits_abc(connexion, code_pharmacie: str, classe: str | None, decalage: int, taille_page: int) -> pl.DataFrame:
    return lire(connexion, """
        SELECT abc.rang, abc.code_produit, produits.libelle, produits.categorie, abc.classe_abc,
               abc.quantite_vendue_12_mois, abc.chiffre_affaires_ht_12_mois
        FROM analyse_abc_produits AS abc
        JOIN dim_produit AS produits USING (code_produit)
        WHERE abc.code_pharmacie = ? AND (? IS NULL OR abc.classe_abc = ?)
        ORDER BY abc.rang
        LIMIT ? OFFSET ?""", [code_pharmacie, classe, classe, taille_page, decalage])


def pharmacies_reelles(connexion) -> list[str]:
    """Codes des pharmacies, sans la pharmacie test : le choix par défaut des filtres."""
    return lire(connexion, """
        SELECT code_pharmacie FROM dim_pharmacie WHERE NOT est_pharmacie_test ORDER BY code_pharmacie
        """)["code_pharmacie"].to_list()


def date_chargement(connexion):
    return lire(connexion, "SELECT date_chargement FROM informations_chargement")["date_chargement"][0]
