"""Requêtes SQL du tableau de bord.

Toutes les valeurs choisies dans l'interface passent en paramètres (?) :
elles ne sont jamais collées dans le texte SQL.
"""
from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from affichage.tableaux import lire


@dataclass(frozen=True)
class Filtres:
    """Choix faits dans la barre latérale."""
    pharmacies: tuple[str, ...]
    mois_debut: str     # AAAA-MM
    mois_fin: str       # AAAA-MM


# Filtre commun : pharmacies choisies et mois compris dans la période.
FILTRE_PHARMACIES_ET_MOIS = "list_contains(?, code_pharmacie) AND mois BETWEEN ? AND ?"


def parametres_filtre(filtres: Filtres) -> list:
    return [list(filtres.pharmacies), filtres.mois_debut, filtres.mois_fin]


# ---------------------------------------------------------------------------
# Listes pour les filtres
# ---------------------------------------------------------------------------
def liste_pharmacies(connexion) -> pl.DataFrame:
    return lire(connexion, """
        SELECT code_pharmacie, nom_pharmacie, ville, taille, est_pharmacie_test
        FROM dim_pharmacie ORDER BY code_pharmacie""")


def liste_mois(connexion) -> list[str]:
    return lire(connexion, "SELECT DISTINCT mois FROM dim_date ORDER BY mois")["mois"].to_list()


def informations_chargement(connexion) -> pl.DataFrame:
    return lire(connexion, "SELECT date_chargement, nombre_tables FROM informations_chargement")


# ---------------------------------------------------------------------------
# Vue d'ensemble
# ---------------------------------------------------------------------------
def indicateurs(connexion, filtres: Filtres) -> dict:
    ventes = lire(connexion, f"""
        SELECT SUM(chiffre_affaires_ttc) AS chiffre_affaires_ttc,
               SUM(chiffre_affaires_ht)  AS chiffre_affaires_ht,
               SUM(marge_estimee_ht)     AS marge_estimee_ht,
               SUM(quantite_vendue)      AS quantite_vendue
        FROM analyse_ventes_mensuelles WHERE {FILTRE_PHARMACIES_ET_MOIS}""", parametres_filtre(filtres))
    tickets = lire(connexion, f"""
        SELECT SUM(nombre_tickets) AS nombre_tickets, SUM(chiffre_affaires_ttc) AS chiffre_affaires_ttc
        FROM analyse_tickets_mensuels WHERE {FILTRE_PHARMACIES_ET_MOIS}""", parametres_filtre(filtres))
    # Sans vente dans la sélection, les sommes sont vides : on les remplace par None (affiché « — »).
    resultat = {colonne: (None if valeur is None else float(valeur))
                for colonne, valeur in ventes.row(0, named=True).items()}
    nombre_tickets = int(tickets["nombre_tickets"][0] or 0)
    resultat["nombre_tickets"] = nombre_tickets
    resultat["panier_moyen_ttc"] = (tickets["chiffre_affaires_ttc"][0] / nombre_tickets) if nombre_tickets else None
    resultat["taux_de_marge"] = (resultat["marge_estimee_ht"] / resultat["chiffre_affaires_ht"]
                                 if resultat["chiffre_affaires_ht"] else None)
    return resultat


def chiffre_affaires_par_mois(connexion, filtres: Filtres) -> pl.DataFrame:
    return lire(connexion, f"""
        SELECT mois,
               ROUND(SUM(chiffre_affaires_ttc), 0) AS chiffre_affaires_ttc,
               ROUND(SUM(marge_estimee_ht), 0)     AS marge_estimee_ht
        FROM analyse_ventes_mensuelles WHERE {FILTRE_PHARMACIES_ET_MOIS}
        GROUP BY mois ORDER BY mois""", parametres_filtre(filtres))


def chiffre_affaires_par_categorie(connexion, filtres: Filtres) -> pl.DataFrame:
    return lire(connexion, f"""
        SELECT categorie,
               ROUND(SUM(chiffre_affaires_ttc), 0) AS chiffre_affaires_ttc,
               ROUND(100 * SUM(marge_estimee_ht) / SUM(chiffre_affaires_ht), 1) AS taux_de_marge_pourcent
        FROM analyse_ventes_mensuelles WHERE {FILTRE_PHARMACIES_ET_MOIS}
        GROUP BY categorie ORDER BY chiffre_affaires_ttc DESC""", parametres_filtre(filtres))


def comparaison_pharmacies(connexion, filtres: Filtres) -> pl.DataFrame:
    return lire(connexion, """
        SELECT tickets.code_pharmacie,
               tickets.code_pharmacie || ' · ' || pharmacies.ville               AS pharmacie,
               pharmacies.taille,
               ROUND(SUM(tickets.chiffre_affaires_ttc), 0)                      AS chiffre_affaires_ttc,
               SUM(tickets.nombre_tickets)                                     AS nombre_tickets,
               ROUND(SUM(tickets.chiffre_affaires_ttc) / SUM(tickets.nombre_tickets), 2) AS panier_moyen_ttc,
               ROUND(SUM(tickets.nombre_tickets) / SUM(tickets.jours_ouverts), 1)        AS tickets_par_jour
        FROM analyse_tickets_mensuels AS tickets
        JOIN dim_pharmacie AS pharmacies USING (code_pharmacie)
        WHERE list_contains(?, tickets.code_pharmacie) AND tickets.mois BETWEEN ? AND ?
        GROUP BY tickets.code_pharmacie, pharmacie, pharmacies.taille
        ORDER BY chiffre_affaires_ttc DESC""", parametres_filtre(filtres))


# ---------------------------------------------------------------------------
# Produits
# ---------------------------------------------------------------------------
def repartition_abc(connexion, code_pharmacie: str) -> pl.DataFrame:
    return lire(connexion, """
        SELECT classe_abc,
               COUNT(*)                                   AS nombre_produits,
               ROUND(SUM(chiffre_affaires_ht_12_mois), 0) AS chiffre_affaires_ht_12_mois
        FROM analyse_abc_produits WHERE code_pharmacie = ?
        GROUP BY classe_abc ORDER BY classe_abc""", [code_pharmacie])


def meilleurs_produits(connexion, code_pharmacie: str, nombre: int = 20) -> pl.DataFrame:
    return lire(connexion, """
        SELECT abc.rang, produits.libelle, produits.categorie, abc.classe_abc,
               abc.quantite_vendue_12_mois, abc.chiffre_affaires_ht_12_mois
        FROM analyse_abc_produits AS abc
        JOIN dim_produit AS produits USING (code_produit)
        WHERE abc.code_pharmacie = ?
        ORDER BY abc.rang LIMIT ?""", [code_pharmacie, nombre])


def saisonnalite(connexion) -> pl.DataFrame:
    return lire(connexion, """
        SELECT categorie, numero_mois, indice_saisonnier
        FROM analyse_saisonnalite_categories ORDER BY categorie, numero_mois""")


# ---------------------------------------------------------------------------
# Têtes de gondole
# ---------------------------------------------------------------------------
def effet_par_exposition(connexion) -> pl.DataFrame:
    return lire(connexion, """
        SELECT exposition, nombre_diffusions, ventes_pendant, ventes_attendues_sans_mise_en_avant,
               ventes_supplementaires, effet_moyen
        FROM analyse_effet_mises_en_avant_synthese
        WHERE categorie = 'Toutes catégories' ORDER BY effet_moyen DESC""")


def effet_tetes_de_gondole_par_categorie(connexion) -> pl.DataFrame:
    return lire(connexion, """
        SELECT categorie, nombre_diffusions, ventes_supplementaires, effet_moyen
        FROM analyse_effet_mises_en_avant_synthese
        WHERE exposition = 'TETE_DE_GONDOLE' AND categorie <> 'Toutes catégories'
        ORDER BY effet_moyen DESC""")


# ---------------------------------------------------------------------------
# Achats et stock
# ---------------------------------------------------------------------------
def unites_gratuites(connexion) -> pl.DataFrame:
    return lire(connexion, """
        SELECT raison_sociale AS fournisseur, annee, unites_gratuites_recues, taux_gratuite_pourcent,
               valeur_unites_gratuites_ht
        FROM analyse_unites_gratuites
        WHERE type_fournisseur = 'LABORATOIRE'
        ORDER BY annee, valeur_unites_gratuites_ht DESC""")


def service_fournisseurs(connexion) -> pl.DataFrame:
    return lire(connexion, """
        SELECT raison_sociale AS fournisseur, lignes_recues, lignes_en_rupture, lignes_partielles,
               taux_service_pourcent, delai_moyen_jours
        FROM analyse_service_fournisseurs ORDER BY taux_service_pourcent""")


def stock_par_mois(connexion, filtres: Filtres) -> pl.DataFrame:
    return lire(connexion, f"""
        SELECT mois,
               ROUND(SUM(valeur_stock_ht), 0)   AS valeur_stock_ht,
               ROUND(AVG(couverture_jours), 1)  AS couverture_jours_moyenne,
               ROUND(SUM(demarque_ht), 0)       AS demarque_ht
        FROM analyse_stock_mensuel WHERE {FILTRE_PHARMACIES_ET_MOIS}
        GROUP BY mois ORDER BY mois""", parametres_filtre(filtres))


# ---------------------------------------------------------------------------
# Qualité des données
# ---------------------------------------------------------------------------
def tables_disponibles(connexion) -> set[str]:
    return set(lire(connexion, "SELECT table_name FROM information_schema.tables")["table_name"])


def qualite_par_table(connexion) -> pl.DataFrame:
    return lire(connexion, "SELECT * FROM qualite_par_table ORDER BY lignes_lues DESC")


def qualite_par_regle(connexion) -> pl.DataFrame:
    return lire(connexion, "SELECT * FROM qualite_par_regle ORDER BY statut, nombre_lignes DESC")
