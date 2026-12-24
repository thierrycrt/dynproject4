"""Contrôle d'une table : lecture, corrections, règles, puis tri en propre / isolé / rejeté.

Chaque ligne reçoit un statut :
  PROPRE : la ligne passe tous les contrôles (éventuellement après correction) ;
  ISOLE  : la ligne est juste mais à traiter à part (retour client) ;
  REJETE : la ligne est fausse, elle part en quarantaine avec la règle qui l'a arrêtée.
La première règle qui arrête une ligne est la seule retenue.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from .normalisation import (NOMBRE_AVEC_POINT, cle_de_comparaison, ean13_valide, ecriture_de_reference, en_nombre,
                            est_au_format)
from .schemas import Table

PROPRE, ISOLE, REJETE = "PROPRE", "ISOLE", "REJETE"
# Colonnes ajoutées pour suivre chaque ligne. Elles ne sont pas écrites dans les données propres.
COLONNES_SUIVI = ["fichier_source", "numero_ligne_source", "ligne_source", "statut", "regle", "detail",
                  "nombre_corrections"]


class TableControlee:
    """Les lignes d'une table, leurs valeurs (corrigées) et leur statut."""

    def __init__(self, table: Table, lignes: pd.DataFrame) -> None:
        self.table = table
        self.lignes = lignes
        self.corrections: list[pd.DataFrame] = []

    @property
    def colonnes_donnees(self) -> list[str]:
        return list(self.table.colonnes)

    def encore_propres(self) -> pd.Series:
        return self.lignes.statut == PROPRE

    def arreter(self, masque: pd.Series, statut: str, regle: str, detail: str | pd.Series = "") -> None:
        """Donne un statut aux lignes du masque qui sont encore propres."""
        a_arreter = masque.fillna(False).astype(bool) & self.encore_propres()
        self.lignes.loc[a_arreter, "statut"] = statut
        self.lignes.loc[a_arreter, "regle"] = regle
        self.lignes.loc[a_arreter, "detail"] = detail[a_arreter] if isinstance(detail, pd.Series) else detail

    def corriger(self, colonne: str, nouvelles_valeurs: pd.Series, regle: str) -> None:
        """Remplace des valeurs et note chaque correction."""
        anciennes_valeurs = self.lignes[colonne]
        change = nouvelles_valeurs != anciennes_valeurs
        if not change.any():
            return
        self.corrections.append(pd.DataFrame({
            "table": self.table.nom,
            "fichier_source": self.lignes.loc[change, "fichier_source"],
            "numero_ligne_source": self.lignes.loc[change, "numero_ligne_source"],
            "colonne": colonne,
            "valeur_avant": anciennes_valeurs[change],
            "valeur_apres": nouvelles_valeurs[change],
            "regle": regle,
            "ligne_source": self.lignes.loc[change, "ligne_source"],
        }))
        self.lignes.loc[change, colonne] = nouvelles_valeurs[change]
        self.lignes.loc[change, "nombre_corrections"] += 1

    def cles_valides(self, colonnes: tuple[str, ...]) -> set:
        """Clés des lignes gardées (propres ou isolées), pour les contrôles de référence."""
        gardees = self.lignes[self.lignes.statut != REJETE]
        return set(gardees[list(colonnes)].itertuples(index=False, name=None))


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------
def lire_table(dossier_source: Path, table: Table) -> TableControlee:
    """Lit tous les fichiers de la table comme du texte : aucune valeur n'est transformée à la lecture."""
    fichiers = sorted(dossier_source.glob(table.motif_fichiers))
    if not fichiers:
        raise FileNotFoundError(f"aucun fichier pour la table {table.nom} ({table.motif_fichiers})")
    morceaux = []
    for fichier in fichiers:
        contenu = pd.read_csv(fichier, sep=";", dtype=str, keep_default_na=False, encoding="utf-8")
        colonnes_manquantes = set(table.colonnes) - set(contenu.columns)
        if colonnes_manquantes:
            raise ValueError(f"{fichier.name} : colonnes manquantes {sorted(colonnes_manquantes)}")
        # Texte exact de la ligne, pour la retrouver dans le fichier source.
        colonnes_fichier = list(contenu.columns)
        contenu["ligne_source"] = contenu[colonnes_fichier[0]].str.cat(contenu[colonnes_fichier[1:]], sep=";")
        contenu["fichier_source"] = fichier.relative_to(dossier_source).as_posix()
        contenu["numero_ligne_source"] = np.arange(2, len(contenu) + 2)   # ligne 1 = en-tête
        morceaux.append(contenu[list(table.colonnes) + ["ligne_source", "fichier_source", "numero_ligne_source"]])
    lignes = pd.concat(morceaux, ignore_index=True)
    lignes["statut"] = PROPRE
    lignes["regle"] = ""
    lignes["detail"] = ""
    lignes["nombre_corrections"] = 0
    return TableControlee(table, lignes)


# ---------------------------------------------------------------------------
# Étape 1 : corrections (la valeur est juste mais mal écrite)
# ---------------------------------------------------------------------------
def appliquer_corrections(controlee: TableControlee) -> None:
    for colonne, type_colonne in controlee.table.colonnes.items():
        valeurs = controlee.lignes[colonne]
        # Espaces en trop au début, à la fin, ou doublés au milieu d'un texte.
        if type_colonne == "texte":
            controlee.corriger(colonne, valeurs.str.split().str.join(" "), "ESPACES_EN_TROP")
        else:
            controlee.corriger(colonne, valeurs.str.strip(), "ESPACES_EN_TROP")
        valeurs = controlee.lignes[colonne]
        if type_colonne == "code":
            controlee.corriger(colonne, valeurs.str.upper(), "CODE_EN_MINUSCULES")
        if type_colonne == "decimal":
            avec_point = valeurs.str.fullmatch(NOMBRE_AVEC_POINT)
            controlee.corriger(colonne, valeurs.where(~avec_point, valeurs.str.replace(".", ",", regex=False)),
                               "POINT_DECIMAL")
    # Même texte écrit de plusieurs façons : on garde l'écriture la plus fréquente.
    for colonne in controlee.table.textes_a_unifier:
        valeurs = controlee.lignes[colonne]
        reference = ecriture_de_reference(valeurs[valeurs != ""])
        unifiees = valeurs.map(lambda valeur: reference.get(cle_de_comparaison(valeur), valeur))
        controlee.corriger(colonne, unifiees, "ECRITURE_UNIFIEE")


# ---------------------------------------------------------------------------
# Étape 2 : valeurs manquantes et formats
# ---------------------------------------------------------------------------
def controler_valeurs(controlee: TableControlee) -> None:
    for colonne in controlee.table.colonnes:
        if colonne not in controlee.table.facultatives:
            controlee.arreter(controlee.lignes[colonne] == "", REJETE, "VALEUR_MANQUANTE", f"{colonne} vide")
    for colonne, type_colonne in controlee.table.colonnes.items():
        valeurs = controlee.lignes[colonne]
        renseignee = valeurs != ""
        controlee.arreter(renseignee & ~est_au_format(valeurs, type_colonne), REJETE, "TYPE_INVALIDE",
                          f"{colonne} n'est pas au format {type_colonne}")


# ---------------------------------------------------------------------------
# Étape 3 : règles métier sur une ligne
# ---------------------------------------------------------------------------
def controler_regles_metier(controlee: TableControlee, date_extraction: dt.date) -> None:
    table = controlee.table
    lignes = controlee.lignes

    # Dates : jamais après la date d'extraction, et dans le mois du fichier mensuel.
    for colonne, type_colonne in table.colonnes.items():
        if type_colonne == "date" and "validite" not in colonne and colonne not in ("date_fin", "date_livraison_prevue"):
            controlee.arreter(lignes[colonne] > date_extraction.isoformat(), REJETE, "DATE_FUTURE",
                              f"{colonne} après le {date_extraction:%d/%m/%Y}")
    if table.date_du_fichier_mensuel:
        mois_du_fichier = lignes.fichier_source.str.extract(r"_(\d{4}-\d{2})\.csv$")[0]
        mois_de_la_ligne = lignes[table.date_du_fichier_mensuel].str[:7]
        controlee.arreter(mois_de_la_ligne != mois_du_fichier, REJETE, "DATE_HORS_MOIS_DU_FICHIER",
                          f"{table.date_du_fichier_mensuel} hors du mois du fichier")

    if table.nom == "produits":
        controlee.arreter(~lignes.code_ean13.map(ean13_valide), REJETE, "EAN_INVALIDE", "clé de contrôle EAN fausse")

    if table.nom in ("inventaires", "stock_initial"):
        controlee.arreter(en_nombre(lignes.quantite_en_stock) < 0, REJETE, "STOCK_NEGATIF", "stock inférieur à zéro")

    if table.nom == "tickets":
        montant = en_nombre(lignes.montant_ttc)
        controlee.arreter(montant < 0, ISOLE, "RETOUR_CLIENT", "montant négatif : retour à traiter à part")
        ecart = en_nombre(lignes.montant_avant_remise_ttc) - en_nombre(lignes.remise_ttc) - montant
        controlee.arreter(ecart.abs() > 0.011, REJETE, "MONTANT_INCOHERENT", "montant ≠ avant remise − remise")

    if table.nom == "lignes_tickets":
        quantite = en_nombre(lignes.quantite)
        controlee.arreter(quantite < 0, ISOLE, "RETOUR_CLIENT", "quantité négative : retour à traiter à part")
        controlee.arreter(quantite == 0, REJETE, "QUANTITE_NULLE", "quantité égale à zéro")
        attendu = (quantite * en_nombre(lignes.prix_unitaire_ttc)).round(2) - en_nombre(lignes.remise_ttc)
        controlee.arreter((attendu - en_nombre(lignes.montant_ttc)).abs() > 0.011, REJETE, "MONTANT_INCOHERENT",
                          "montant ≠ quantité × prix − remise")

    if table.nom in ("lignes_commande", "demarque", "dotations_gratuites", "manquants"):
        colonne_quantite = {"lignes_commande": "quantite_commandee",
                            "manquants": "quantite_non_servie"}.get(table.nom, "quantite")
        controlee.arreter(en_nombre(lignes[colonne_quantite]) <= 0, REJETE, "QUANTITE_NON_POSITIVE",
                          f"{colonne_quantite} doit être positive")


# ---------------------------------------------------------------------------
# Étape 4 : doublons
# ---------------------------------------------------------------------------
def controler_doublons(controlee: TableControlee, codes_references_ailleurs: set | None = None) -> None:
    """Doublons exacts, puis doublons de clé.

    À clé égale, on garde : la ligne sans correction, puis (tickets) la plus tôt dans la journée,
    puis la première du fichier.
    """
    lignes = controlee.lignes
    colonnes = controlee.colonnes_donnees
    en_lice = controlee.encore_propres()
    doublon_exact = lignes[en_lice].duplicated(subset=colonnes, keep="first")
    controlee.arreter(doublon_exact.reindex(lignes.index, fill_value=False), REJETE, "DOUBLON_EXACT",
                      "ligne identique déjà présente")

    cle = list(controlee.table.cle)
    if cle:
        en_lice = controlee.encore_propres()
        ordre_de_tri = ["nombre_corrections"]
        if controlee.table.nom == "tickets":
            ordre_de_tri.append("heure_vente")
        ordre_de_tri += ["fichier_source", "numero_ligne_source"]
        candidates = lignes[en_lice].sort_values(ordre_de_tri, kind="stable")
        doublon_cle = candidates.duplicated(subset=cle, keep="first")
        controlee.arreter(doublon_cle.reindex(lignes.index, fill_value=False), REJETE, "DOUBLON_CLE",
                          "même " + " + ".join(cle) + " qu'une autre ligne")

    if controlee.table.nom == "produits":
        # Même code EAN sous deux codes produits : on garde celui que les pharmacies utilisent.
        en_lice = controlee.encore_propres()
        candidates = lignes[en_lice].copy()
        candidates["inutilise"] = ~candidates.code_produit.isin(codes_references_ailleurs or set())
        candidates = candidates.sort_values(["inutilise", "nombre_corrections", "numero_ligne_source"], kind="stable")
        doublon_ean = candidates.duplicated(subset=["code_ean13"], keep="first")
        controlee.arreter(doublon_ean.reindex(lignes.index, fill_value=False), REJETE, "EAN_EN_DOUBLE",
                          "code EAN déjà utilisé par un autre produit")


# ---------------------------------------------------------------------------
# Étape 5 : références vers d'autres tables
# ---------------------------------------------------------------------------
def controler_references(controlee: TableControlee, tables_controlees: dict[str, TableControlee]) -> None:
    for reference in controlee.table.references:
        cible = tables_controlees[reference.table_cible]
        cles_connues = cible.cles_valides(reference.colonnes_cible)
        valeurs = controlee.lignes[list(reference.colonnes)].itertuples(index=False, name=None)
        inconnue = pd.Series([valeur not in cles_connues for valeur in valeurs], index=controlee.lignes.index)
        controlee.arreter(inconnue, REJETE, "REFERENCE_INCONNUE",
                          " + ".join(reference.colonnes) + f" absent de {reference.table_cible}")


# ---------------------------------------------------------------------------
# Étape 6 : règles entre tables
# ---------------------------------------------------------------------------
def controler_surlivraison(receptions: TableControlee, lignes_commande: TableControlee) -> None:
    """Une réception ne peut pas dépasser la quantité commandée."""
    commandees = lignes_commande.lignes[lignes_commande.lignes.statut != REJETE]
    quantite_commandee = commandees.set_index(["code_commande", "numero_ligne"]).quantite_commandee
    cle = pd.MultiIndex.from_frame(receptions.lignes[["code_commande", "numero_ligne"]])
    commande = en_nombre(quantite_commandee.reindex(cle).reset_index(drop=True)).set_axis(receptions.lignes.index)
    receptions.arreter(en_nombre(receptions.lignes.quantite_recue) > commande, REJETE, "SURLIVRAISON",
                       "quantité reçue supérieure à la quantité commandée")


def controler_tickets_sans_ligne(tickets: TableControlee, lignes_tickets: TableControlee) -> None:
    """Un ticket dont aucune ligne n'est gardée est rejeté."""
    codes_avec_ligne = set(lignes_tickets.lignes.loc[lignes_tickets.lignes.statut != REJETE, "code_ticket"])
    tickets.arreter(~tickets.lignes.code_ticket.isin(codes_avec_ligne), REJETE, "TICKET_SANS_LIGNE_VALIDE",
                    "aucune ligne valide pour ce ticket")
