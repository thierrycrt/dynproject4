"""Calculs propres à l'API pour les pages reprises de la V2 : prévision et risque de rupture.

Les autres calculs (fiche produit, fiche emplacement, parc) ne sont plus copiés ici :
l'API lit directement le module de la phase 3, phase3_chargement_affichage/pages_html/calculs.py.
Ce fichier garde seulement ce que l'API présente autrement que les pages :
  prévision         : recherche par texte et nombre de produits limité ;
  risque de rupture : un seul horizon, filtre par niveau, noms de champs de l'API.
Toutes les valeurs reçues passent en paramètres SQL (« ? »).
"""
from __future__ import annotations

import numpy as np
import polars as pl

# Module de la phase 3. Son dossier est ajouté au chemin Python par api/application.py.
from pages_html import calculs

# Fonctions communes reprises de calculs.py (une seule version du code).
lire = calculs.lire
arrondi = calculs.arrondi
HORIZONS_RUPTURE = calculs.HORIZONS_RUPTURE


# ---------------------------------------------------------------------------------- prévision
def prevision(connexion, code_pharmacie: str, texte: str | None, nombre: int) -> dict:
    """Erreur de chaque méthode, erreur par catégorie, demande prévue totale et par produit."""
    # Moins de 86 semaines de données : la phase 2 n'a pas pu faire de prévision (tables vides).
    nombre_lignes = lire(connexion, "SELECT COUNT(*) AS nombre FROM analyse_prevision_evaluation "
                                    "WHERE code_pharmacie = ?", [code_pharmacie])["nombre"][0]
    if nombre_lignes == 0:
        return {"code_pharmacie": code_pharmacie, "evaluation": [], "categories": [], "totaux": [], "produits": []}
    evaluation = lire(connexion, """
        SELECT methode, horizon, mae, wape_pourcent, biais_pourcent, debut_test, fin_test
        FROM analyse_prevision_evaluation WHERE code_pharmacie = ? ORDER BY methode, horizon""", [code_pharmacie])
    categories = lire(connexion, """
        SELECT categorie, mae, wape_pourcent, biais_pourcent
        FROM analyse_prevision_categories WHERE code_pharmacie = ? ORDER BY wape_pourcent""", [code_pharmacie])
    totaux = lire(connexion, """
        SELECT semaine_cible, horizon, SUM(demande_prevue) AS demande_prevue
        FROM analyse_prevision_ventes WHERE code_pharmacie = ? GROUP BY ALL ORDER BY horizon""", [code_pharmacie])
    produits = lire(connexion, """
        WITH par_produit AS (
            SELECT code_produit,
                   SUM(demande_prevue) AS demande_prevue_4_semaines,
                   MAX(demande_derniere_semaine) AS demande_derniere_semaine,
                   MAX(moyenne_4_semaines) AS moyenne_4_semaines,
                   list(demande_prevue ORDER BY horizon) AS demande_par_semaine
            FROM analyse_prevision_ventes WHERE code_pharmacie = ? GROUP BY code_produit
        )
        SELECT par_produit.*, produits.libelle, produits.categorie
        FROM par_produit JOIN dim_produit AS produits USING (code_produit)
        WHERE ? IS NULL OR code_produit ILIKE '%' || ? || '%' OR produits.libelle ILIKE '%' || ? || '%'
        ORDER BY demande_prevue_4_semaines DESC, code_produit
        LIMIT ?""", [code_pharmacie, texte, texte, texte, nombre])
    return {
        "code_pharmacie": code_pharmacie,
        "evaluation": evaluation.with_columns(pl.col("debut_test", "fin_test").cast(pl.String)).to_dicts(),
        "categories": categories.to_dicts(),
        "totaux": [{"semaine_cible": str(ligne["semaine_cible"])[:10], "horizon": ligne["horizon"],
                    "demande_prevue": round(ligne["demande_prevue"])} for ligne in totaux.iter_rows(named=True)],
        "produits": [{"code_produit": ligne["code_produit"], "libelle": ligne["libelle"], "categorie": ligne["categorie"],
                      "demande_derniere_semaine": arrondi(ligne["demande_derniere_semaine"]),
                      "moyenne_4_semaines": arrondi(ligne["moyenne_4_semaines"]),
                      "demande_par_semaine": [arrondi(valeur) for valeur in ligne["demande_par_semaine"]],
                      "demande_prevue_4_semaines": arrondi(ligne["demande_prevue_4_semaines"])}
                     for ligne in produits.iter_rows(named=True)],
    }



# ---------------------------------------------------------------------------------- risque de rupture
def risques_rupture(connexion, code_pharmacie: str, horizon: int, niveau: str | None, nombre: int) -> dict:
    """Compteurs de la tuile et produits les plus à risque à l'horizon choisi.

    Les chiffres viennent de calculs.risques_rupture_de_la_pharmacie (phase 3).
    Les produits déjà en rupture ne sont pas renvoyés : ni dans la liste, ni dans les compteurs.
    """
    if horizon not in HORIZONS_RUPTURE:
        raise ValueError("horizon inconnu")
    resultat = calculs.risques_rupture_de_la_pharmacie(connexion, code_pharmacie)

    # Filtre par niveau (probable, à surveiller, faible), puis les plus risqués d'abord (règle de la V2).
    produits = resultat["produits"]
    if niveau is not None:
        produits = [produit for produit in produits if produit[f"risque_{horizon}j"] == niveau]
    produits = calculs.selection_tuile(produits, horizon, nombre)

    # Compteurs : la date en texte, les nombres en entiers.
    # rupture_probable_15j -> rupture_probable_15_jours (plus lisible en camelCase : ruptureProbable15Jours).
    compteurs = {}
    for cle, valeur in resultat["compteurs"].items():
        nouvelle_cle = cle[:-1] + "_jours" if cle.endswith("j") else cle
        compteurs[nouvelle_cle] = str(valeur)[:10] if cle == "date_calcul" else int(valeur)

    return {"code_pharmacie": code_pharmacie, "horizon": horizon, "compteurs": compteurs,
            "produits": [produit_pour_l_api(produit, horizon) for produit in produits]}


def produit_pour_l_api(produit: dict, horizon: int) -> dict:
    """Une ligne produit avec les noms de champs de l'API (inchangés depuis la V2)."""
    return {
        "code_produit": produit["code_produit"], "libelle": produit["libelle"],
        "categorie": produit["categorie"], "marque": produit["marque"],
        "code_fournisseur": produit["code_fournisseur"], "stock_actuel": produit["stock_actuel"],
        "en_cours_fournisseur": produit["en_cours_fournisseur"],
        "demande_moyenne_jour": produit["demande_moyenne_jour"], "couverture_jours": produit["couverture_jours"],
        "proba_rupture_15_jours": produit["proba_rupture_15j"],
        "proba_rupture_30_jours": produit["proba_rupture_30j"],
        "proba_rupture_60_jours": produit["proba_rupture_60j"],
        "proba_sans_commande_15_jours": produit["proba_sans_commande_15j"],
        "proba_sans_commande_30_jours": produit["proba_sans_commande_30j"],
        "proba_sans_commande_60_jours": produit["proba_sans_commande_60j"],
        "risque": produit[f"risque_{horizon}j"],
        "jour_rupture_median": produit["jour_rupture_median"],
    }


def nettoyer(valeur):
    """Convertit les types numpy en types Python (pour le JSON)."""
    if isinstance(valeur, dict):
        return {cle: nettoyer(element) for cle, element in valeur.items()}
    if isinstance(valeur, list):
        return [nettoyer(element) for element in valeur]
    if isinstance(valeur, np.generic):
        return valeur.item()
    return valeur
