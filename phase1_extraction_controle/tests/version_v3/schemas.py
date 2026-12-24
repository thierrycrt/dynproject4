"""Description des tables attendues : fichiers, colonnes, types, clés et références.

Types de colonnes :
  code    : identifiant (lettres majuscules, chiffres, « - » et « _ ») ;
  texte   : texte libre ;
  entier  : nombre entier, éventuellement négatif ;
  decimal : nombre avec une virgule décimale (12,5) ;
  date    : AAAA-MM-JJ ;
  heure   : HH:MM ;
  booleen : True ou False ;
  ean     : code EAN à 13 chiffres.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Reference:
    """Les valeurs de « colonnes » doivent exister dans la table cible."""
    colonnes: tuple[str, ...]
    table_cible: str
    colonnes_cible: tuple[str, ...]


@dataclass(frozen=True)
class Table:
    nom: str
    motif_fichiers: str                     # exemple : "ventes/tickets_*.csv"
    colonnes: dict[str, str]                # nom de colonne -> type
    cle: tuple[str, ...]                    # colonnes qui identifient une ligne
    facultatives: tuple[str, ...] = ()      # colonnes qui peuvent être vides
    references: tuple[Reference, ...] = ()
    # Colonnes de texte dont l'écriture est unifiée (casse, accents, espaces).
    textes_a_unifier: tuple[str, ...] = ()
    # Colonne de date à comparer au mois inscrit dans le nom du fichier.
    date_du_fichier_mensuel: str | None = None


TABLES: list[Table] = [
    # ------------------------------------------------------------------ référentiels
    Table("fournisseurs", "referentiels/fournisseurs.csv",
          {"code_fournisseur": "code", "raison_sociale": "texte", "type_fournisseur": "code",
           "delai_livraison_jours": "entier"},
          cle=("code_fournisseur",)),
    Table("produits", "referentiels/produits.csv",
          {"code_produit": "code", "code_ean13": "ean", "categorie": "texte", "taux_tva": "decimal", "marque": "texte",
           "libelle": "texte", "contenance": "texte", "prix_achat_ht": "decimal", "prix_public_conseille_ttc": "decimal",
           "unites_par_colis": "entier", "code_laboratoire": "code", "ventes_moyennes_jour": "decimal",
           "date_creation": "date"},
          cle=("code_produit",),
          references=(Reference(("code_laboratoire",), "fournisseurs", ("code_fournisseur",)),),
          textes_a_unifier=("categorie", "marque")),
    Table("pharmacies", "referentiels/pharmacies.csv",
          {"code_pharmacie": "code", "nom_pharmacie": "texte", "code_postal": "code", "ville": "texte", "region": "texte",
           "typologie": "texte", "taille": "texte", "surface_m2": "entier", "nombre_tetes_de_gondole": "entier",
           "nombre_vitrines": "entier", "code_grossiste_principal": "code", "facteur_volume": "decimal",
           "indice_prix": "decimal", "est_pharmacie_test": "booleen"},
          cle=("code_pharmacie",),
          references=(Reference(("code_grossiste_principal",), "fournisseurs", ("code_fournisseur",)),)),
    Table("emplacements", "referentiels/emplacements.csv",
          {"code_emplacement": "code", "code_pharmacie": "code", "type_emplacement": "code", "libelle_emplacement": "texte"},
          cle=("code_emplacement",),
          references=(Reference(("code_pharmacie",), "pharmacies", ("code_pharmacie",)),)),
    Table("assortiment", "referentiels/assortiment.csv",
          {"code_pharmacie": "code", "code_produit": "code", "code_fournisseur_habituel": "code",
           "stock_cible_initial": "entier"},
          cle=("code_pharmacie", "code_produit"),
          references=(Reference(("code_pharmacie",), "pharmacies", ("code_pharmacie",)),
                      Reference(("code_produit",), "produits", ("code_produit",)),
                      Reference(("code_fournisseur_habituel",), "fournisseurs", ("code_fournisseur",)))),
    Table("tarifs_vente", "referentiels/tarifs_vente.csv",
          {"code_pharmacie": "code", "code_produit": "code", "annee": "entier", "prix_vente_ttc": "decimal"},
          cle=("code_pharmacie", "code_produit", "annee"),
          references=(Reference(("code_pharmacie", "code_produit"), "assortiment", ("code_pharmacie", "code_produit")),)),
    Table("conditions_unites_gratuites", "referentiels/conditions_unites_gratuites.csv",
          {"code_fournisseur": "code", "code_produit": "code", "quantite_palier": "entier",
           "unites_gratuites_par_palier": "entier", "date_debut_validite": "date", "date_fin_validite": "date"},
          cle=("code_fournisseur", "code_produit"),
          references=(Reference(("code_fournisseur",), "fournisseurs", ("code_fournisseur",)),
                      Reference(("code_produit",), "produits", ("code_produit",)))),
    Table("ruptures_fournisseurs", "achats/ruptures_fournisseurs.csv",
          {"code_rupture": "code", "code_produit": "code", "code_fournisseur": "code", "date_debut": "date",
           "date_fin": "date", "motif": "texte"},
          cle=("code_rupture",),
          references=(Reference(("code_produit",), "produits", ("code_produit",)),)),
    # ------------------------------------------------------------------ marketing
    Table("campagnes", "marketing/campagnes.csv",
          {"code_campagne": "code", "date_debut": "date", "date_fin": "date", "nombre_semaines": "entier",
           "categorie": "texte", "marque": "texte", "libelle_campagne": "texte", "codes_produits": "texte"},
          cle=("code_campagne",)),
    Table("diffusions", "marketing/diffusions.csv",
          {"code_diffusion": "code", "code_pharmacie": "code", "code_emplacement": "code", "type_emplacement": "code",
           "code_produit": "code", "date_debut": "date", "date_fin": "date", "nombre_semaines": "entier",
           "code_campagne": "code"},
          cle=("code_diffusion",), facultatives=("code_campagne",),
          references=(Reference(("code_emplacement",), "emplacements", ("code_emplacement",)),
                      Reference(("code_pharmacie", "code_produit"), "assortiment", ("code_pharmacie", "code_produit")))),
    # ------------------------------------------------------------------ stock
    Table("stock_initial", "stock/stock_initial.csv",
          {"code_pharmacie": "code", "code_produit": "code", "date_stock": "date", "quantite_en_stock": "entier"},
          cle=("code_pharmacie", "code_produit"),
          references=(Reference(("code_pharmacie", "code_produit"), "assortiment", ("code_pharmacie", "code_produit")),)),
    Table("inventaires", "stock/inventaires_*.csv",
          {"code_pharmacie": "code", "code_produit": "code", "date_inventaire": "date", "quantite_en_stock": "entier"},
          cle=("code_pharmacie", "code_produit", "date_inventaire"),
          references=(Reference(("code_pharmacie", "code_produit"), "assortiment", ("code_pharmacie", "code_produit")),),
          date_du_fichier_mensuel="date_inventaire"),
    Table("demarque", "stock/demarque.csv",
          {"code_pharmacie": "code", "date_demarque": "date", "code_produit": "code", "quantite": "entier",
           "motif": "code"},
          cle=(),     # plusieurs démarques identiques le même jour sont possibles
          references=(Reference(("code_pharmacie", "code_produit"), "assortiment", ("code_pharmacie", "code_produit")),)),
    Table("dotations_gratuites", "stock/dotations_gratuites.csv",
          {"code_pharmacie": "code", "date_reception": "date", "code_produit": "code", "quantite": "entier",
           "code_campagne": "code"},
          cle=(), facultatives=("code_campagne",),
          references=(Reference(("code_pharmacie", "code_produit"), "assortiment", ("code_pharmacie", "code_produit")),)),
    # ------------------------------------------------------------------ achats
    Table("commandes", "achats/commandes_*.csv",
          {"code_commande": "code", "code_pharmacie": "code", "code_fournisseur": "code", "date_commande": "date",
           "date_livraison_prevue": "date", "nombre_lignes": "entier"},
          cle=("code_commande",),
          references=(Reference(("code_pharmacie",), "pharmacies", ("code_pharmacie",)),
                      Reference(("code_fournisseur",), "fournisseurs", ("code_fournisseur",))),
          date_du_fichier_mensuel="date_commande"),
    Table("lignes_commande", "achats/lignes_commande_*.csv",
          {"code_commande": "code", "numero_ligne": "entier", "code_produit": "code", "quantite_commandee": "entier",
           "unites_gratuites_prevues": "entier", "prix_achat_ht": "decimal", "date_commande": "date"},
          cle=("code_commande", "numero_ligne"),
          references=(Reference(("code_commande",), "commandes", ("code_commande",)),
                      Reference(("code_produit",), "produits", ("code_produit",))),
          date_du_fichier_mensuel="date_commande"),
    Table("lignes_reception", "achats/lignes_reception_*.csv",
          {"code_commande": "code", "numero_ligne": "entier", "code_produit": "code", "date_reception": "date",
           "quantite_recue": "entier", "unites_gratuites_recues": "entier", "motif_ecart": "code",
           "code_pharmacie": "code"},
          cle=("code_commande", "numero_ligne"), facultatives=("motif_ecart",),
          references=(Reference(("code_commande", "numero_ligne"), "lignes_commande", ("code_commande", "numero_ligne")),),
          date_du_fichier_mensuel="date_reception"),
    # ------------------------------------------------------------------ ventes
    Table("tickets", "ventes/tickets_*.csv",
          {"code_ticket": "code", "code_pharmacie": "code", "date_vente": "date", "heure_vente": "heure",
           "nombre_lignes": "entier", "nombre_articles": "entier", "montant_avant_remise_ttc": "decimal",
           "remise_ttc": "decimal", "montant_ttc": "decimal", "mode_paiement": "code"},
          cle=("code_ticket",),
          references=(Reference(("code_pharmacie",), "pharmacies", ("code_pharmacie",)),),
          date_du_fichier_mensuel="date_vente"),
    Table("lignes_tickets", "ventes/lignes_tickets_*.csv",
          {"code_ticket": "code", "numero_ligne": "entier", "code_produit": "code", "quantite": "entier",
           "prix_unitaire_ttc": "decimal", "remise_ttc": "decimal", "montant_ttc": "decimal", "date_vente": "date",
           "code_pharmacie": "code"},
          cle=("code_ticket", "numero_ligne"),
          references=(Reference(("code_ticket",), "tickets", ("code_ticket",)),
                      Reference(("code_produit",), "produits", ("code_produit",))),
          date_du_fichier_mensuel="date_vente"),
    # Demandes non servies (stock vide), notées au comptoir.
    Table("manquants", "ventes/manquants_*.csv",
          {"code_pharmacie": "code", "date_manquant": "date", "code_produit": "code", "quantite_non_servie": "entier"},
          cle=("code_pharmacie", "date_manquant", "code_produit"),
          references=(Reference(("code_pharmacie", "code_produit"), "assortiment", ("code_pharmacie", "code_produit")),),
          date_du_fichier_mensuel="date_manquant"),
]

TABLES_PAR_NOM = {table.nom: table for table in TABLES}
