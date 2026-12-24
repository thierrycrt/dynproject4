"""Les règles qui se vérifient sur une seule ligne, écrites en SQL.

Chaque règle a une condition SQL : si elle est vraie, la ligne est arrêtée.
L'ordre compte : la première règle vraie est la seule retenue.
Les règles entre plusieurs lignes (doublons, références) sont dans traitement.py.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from .base_de_travail import texte_sql
from .schemas import Table

PROPRE, ISOLE, REJETE = "PROPRE", "ISOLE", "REJETE"

# Ces dates peuvent être après la date d'extraction.
DATES_FUTURES_PERMISES = ("date_fin", "date_livraison_prevue")
# Tables dont une quantité doit être positive.
COLONNE_QUANTITE_POSITIVE = {
    "lignes_commande": "quantite_commandee",
    "demarque": "quantite",
    "dotations_gratuites": "quantite",
    "manquants": "quantite_non_servie",
}


@dataclass(frozen=True)
class Regle:
    condition_sql: str      # vraie quand la ligne doit être arrêtée
    statut: str             # ISOLE ou REJETE
    code: str               # exemple : TYPE_INVALIDE
    detail: str             # phrase écrite à côté de la ligne arrêtée


def regles_de_valeur(table: Table) -> list[Regle]:
    """Valeurs obligatoires, puis formats."""
    regles = [Regle(f"{colonne} = ''", REJETE, "VALEUR_MANQUANTE", f"{colonne} vide")
              for colonne in table.colonnes if colonne not in table.facultatives]
    regles += [Regle(f"{colonne} <> '' AND NOT est_au_format_{type_colonne}({colonne})", REJETE, "TYPE_INVALIDE",
                     f"{colonne} n'est pas au format {type_colonne}")
               for colonne, type_colonne in table.colonnes.items() if type_colonne != "texte"]
    return regles


def regles_de_date(table: Table, date_extraction: dt.date, mois_du_fichier: str) -> list[Regle]:
    """Jamais après la date d'extraction, et dans le mois du fichier mensuel."""
    regles = [Regle(f"{colonne} > {texte_sql(date_extraction.isoformat())}", REJETE, "DATE_FUTURE",
                    f"{colonne} après le {date_extraction:%d/%m/%Y}")
              for colonne, type_colonne in table.colonnes.items()
              if type_colonne == "date" and "validite" not in colonne and colonne not in DATES_FUTURES_PERMISES]
    colonne_date = table.date_du_fichier_mensuel
    if colonne_date:
        regles.append(Regle(f"substr({colonne_date}, 1, 7) <> {texte_sql(mois_du_fichier)}", REJETE,
                            "DATE_HORS_MOIS_DU_FICHIER", f"{colonne_date} hors du mois du fichier"))
    return regles


def regles_metier(table: Table) -> list[Regle]:
    """Règles propres à certaines tables : EAN, stock, montants, quantités."""
    if table.nom == "produits":
        return [Regle("NOT cle_ean13_juste(code_ean13)", REJETE, "EAN_INVALIDE", "clé de contrôle EAN fausse")]
    if table.nom in ("inventaires", "stock_initial"):
        return [Regle("en_nombre(quantite_en_stock) < 0", REJETE, "STOCK_NEGATIF", "stock inférieur à zéro")]
    if table.nom == "tickets":
        return [
            Regle("en_nombre(montant_ttc) < 0", ISOLE, "RETOUR_CLIENT", "montant négatif : retour à traiter à part"),
            # Un centime d'écart est accepté (arrondis).
            Regle("abs(en_nombre(montant_avant_remise_ttc) - en_nombre(remise_ttc) - en_nombre(montant_ttc)) > 0.011",
                  REJETE, "MONTANT_INCOHERENT", "montant ≠ avant remise − remise"),
        ]
    if table.nom == "lignes_tickets":
        return [
            Regle("en_nombre(quantite) < 0", ISOLE, "RETOUR_CLIENT", "quantité négative : retour à traiter à part"),
            Regle("en_nombre(quantite) = 0", REJETE, "QUANTITE_NULLE", "quantité égale à zéro"),
            Regle("abs(round(en_nombre(quantite) * en_nombre(prix_unitaire_ttc), 2)"
                  " - en_nombre(remise_ttc) - en_nombre(montant_ttc)) > 0.011",
                  REJETE, "MONTANT_INCOHERENT", "montant ≠ quantité × prix − remise"),
        ]
    if table.nom in COLONNE_QUANTITE_POSITIVE:
        colonne = COLONNE_QUANTITE_POSITIVE[table.nom]
        return [Regle(f"en_nombre({colonne}) <= 0", REJETE, "QUANTITE_NON_POSITIVE", f"{colonne} doit être positive")]
    return []


def regles_sur_une_ligne(table: Table, date_extraction: dt.date, mois_du_fichier: str) -> list[Regle]:
    """Toutes les règles d'une table, dans l'ordre où elles s'appliquent."""
    return (regles_de_valeur(table) + regles_de_date(table, date_extraction, mois_du_fichier) + regles_metier(table))


def numero_de_la_regle_sql(regles: list[Regle]) -> str:
    """CASE SQL : numéro de la première règle vraie, 0 si la ligne passe toutes les règles."""
    cas = "\n".join(f"            WHEN {regle.condition_sql} THEN {numero}" for numero, regle in enumerate(regles, start=1))
    return f"CASE\n{cas}\n            ELSE 0 END"


def liste_des_regles_sql(regles: list[Regle]) -> str:
    """Les règles sous forme de lignes SQL : numéro, statut, code, détail."""
    lignes = [f"(0, {texte_sql(PROPRE)}, '', '')"]
    lignes += [f"({numero}, {texte_sql(regle.statut)}, {texte_sql(regle.code)}, {texte_sql(regle.detail)})"
               for numero, regle in enumerate(regles, start=1)]
    return "VALUES " + ",\n               ".join(lignes)
