"""Résumé et rapport qualité HTML de la phase 1.

Le rapport est un fichier HTML autonome : pas de script, pas de lien externe.
Tout texte venant des données est échappé avant d'être écrit.
"""
from __future__ import annotations

import datetime as dt
import html
from pathlib import Path

import pandas as pd

from .traitement import ISOLE, PROPRE, REJETE, TableControlee

EXPLICATION_DES_REGLES = {
    "VALEUR_MANQUANTE": "Une valeur obligatoire est vide.",
    "TYPE_INVALIDE": "La valeur n'a pas le bon format (texte à la place d'un nombre, date impossible...).",
    "DATE_FUTURE": "La date est après la date d'extraction.",
    "DATE_HORS_MOIS_DU_FICHIER": "La date ne correspond pas au mois du fichier mensuel.",
    "EAN_INVALIDE": "La clé de contrôle du code EAN est fausse.",
    "STOCK_NEGATIF": "Un stock ne peut pas être négatif.",
    "RETOUR_CLIENT": "Montant ou quantité négatifs : retour client, isolé pour être traité à part.",
    "MONTANT_INCOHERENT": "Le montant ne correspond pas au calcul quantité × prix − remise.",
    "QUANTITE_NULLE": "Une ligne de vente avec une quantité nulle.",
    "QUANTITE_NON_POSITIVE": "Une quantité commandée ou mouvementée doit être positive.",
    "DOUBLON_EXACT": "La même ligne apparaît deux fois.",
    "DOUBLON_CLE": "Deux lignes ont le même identifiant (après correction des majuscules et des espaces).",
    "EAN_EN_DOUBLE": "Deux produits ont le même code EAN : on garde celui utilisé par les pharmacies.",
    "REFERENCE_INCONNUE": "La ligne cite un code absent de la table de référence (produit inconnu...).",
    "SURLIVRAISON": "La quantité reçue dépasse la quantité commandée.",
    "TICKET_SANS_LIGNE_VALIDE": "Toutes les lignes du ticket ont été rejetées.",
    "ESPACES_EN_TROP": "Correction : espaces supprimés au début, à la fin ou en double.",
    "CODE_EN_MINUSCULES": "Correction : code remis en majuscules.",
    "POINT_DECIMAL": "Correction : point décimal remplacé par une virgule.",
    "ECRITURE_UNIFIEE": "Correction : même texte écrit autrement (casse, accents), remplacé par l'écriture la plus fréquente.",
}


def resumer(tables_controlees: dict[str, TableControlee], corrections: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Deux tableaux : un résumé par table et un résumé par règle."""
    lignes_resume = []
    morceaux_regles = []
    for nom, controlee in tables_controlees.items():
        statuts = controlee.lignes.statut.value_counts()
        nombre_lues = len(controlee.lignes)
        lignes_resume.append({
            "table": nom, "lignes_lues": nombre_lues, "lignes_propres": int(statuts.get(PROPRE, 0)),
            "lignes_isolees": int(statuts.get(ISOLE, 0)), "lignes_rejetees": int(statuts.get(REJETE, 0)),
            "valeurs_corrigees": int((corrections.table == nom).sum()) if len(corrections) else 0,
            "taux_rejet_pourcent": round(100 * statuts.get(REJETE, 0) / max(nombre_lues, 1), 3),
        })
        arretees = controlee.lignes[controlee.lignes.statut != PROPRE]
        if len(arretees):
            morceaux_regles.append(arretees.groupby(["statut", "regle"]).size().rename("nombre_lignes").reset_index()
                                   .assign(table=nom))
    if len(corrections):
        morceaux_regles.append(corrections.groupby(["table", "regle"]).size().rename("nombre_lignes").reset_index()
                               .assign(statut="CORRIGE"))
    par_regle = (pd.concat(morceaux_regles, ignore_index=True) if morceaux_regles
                 else pd.DataFrame(columns=["table", "statut", "regle", "nombre_lignes"]))
    par_regle = par_regle[["table", "statut", "regle", "nombre_lignes"]].sort_values(["statut", "regle", "table"])
    par_regle["explication"] = par_regle.regle.map(EXPLICATION_DES_REGLES).fillna("")
    return pd.DataFrame(lignes_resume), par_regle.reset_index(drop=True)


def tableau_html(contenu: pd.DataFrame) -> str:
    """Tableau HTML dont chaque cellule est échappée."""
    entete = "".join(f"<th>{html.escape(str(colonne))}</th>" for colonne in contenu.columns)
    corps = "".join("<tr>" + "".join(f"<td>{html.escape(str(valeur))}</td>" for valeur in ligne) + "</tr>"
                    for ligne in contenu.itertuples(index=False))
    return f"<table><thead><tr>{entete}</tr></thead><tbody>{corps}</tbody></table>"


def ecrire_rapport_html(chemin: Path, par_table: pd.DataFrame, par_regle: pd.DataFrame,
                        tables_controlees: dict[str, TableControlee], corrections: pd.DataFrame,
                        date_extraction: dt.date) -> None:
    total_lues = int(par_table.lignes_lues.sum())
    total_rejetees = int(par_table.lignes_rejetees.sum())
    total_isolees = int(par_table.lignes_isolees.sum())
    # Quelques exemples par règle, pour voir concrètement ce qui a été arrêté.
    exemples = []
    for nom, controlee in tables_controlees.items():
        arretees = controlee.lignes[controlee.lignes.statut != PROPRE]
        for _regle, groupe in arretees.groupby("regle"):
            exemples.append(groupe.head(3).assign(table=nom)[["table", "regle", "fichier_source", "numero_ligne_source",
                                                              "detail", "ligne_source"]])
    if len(corrections):
        exemples_corrections = corrections.groupby("regle").head(3)[["table", "regle", "fichier_source",
                                                                     "numero_ligne_source", "colonne", "valeur_avant",
                                                                     "valeur_apres"]]
    else:
        exemples_corrections = pd.DataFrame()
    exemples_html = tableau_html(pd.concat(exemples, ignore_index=True)) if exemples else "<p>Aucune ligne arrêtée.</p>"
    corrections_html = (tableau_html(exemples_corrections) if len(exemples_corrections)
                        else "<p>Aucune correction.</p>")
    page = construire_page(date_extraction, total_lues, total_rejetees, total_isolees, len(corrections),
                           tableau_html(par_table), tableau_html(par_regle), exemples_html, corrections_html)
    chemin.write_text(page, encoding="utf-8")


def milliers(nombre: int) -> str:
    """1234567 -> « 1 234 567 », à la française."""
    return f"{nombre:,}".replace(",", " ")


def construire_page(date_extraction: dt.date, total_lues: int, total_rejetees: int, total_isolees: int,
                    total_corrections: int, par_table_html: str, par_regle_html: str, exemples_html: str,
                    corrections_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><title>Rapport qualité — phase 1</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 2rem; color: #1f2933; }}
h1 {{ font-size: 1.6rem; }} h2 {{ font-size: 1.2rem; margin-top: 2rem; }}
.chiffres {{ display: flex; gap: 1rem; flex-wrap: wrap; }}
.chiffre {{ border: 1px solid #d0d7de; border-radius: 8px; padding: .8rem 1.2rem; }}
.chiffre b {{ display: block; font-size: 1.4rem; }}
table {{ border-collapse: collapse; font-size: .85rem; margin-top: .5rem; }}
th, td {{ border: 1px solid #d0d7de; padding: .3rem .5rem; text-align: left; vertical-align: top; }}
th {{ background: #f3f4f6; }}
</style></head><body>
<h1>Rapport qualité — extraction et contrôle</h1>
<p>Date d'extraction : {date_extraction:%d/%m/%Y}. Les fichiers source n'ont pas été modifiés.</p>
<div class="chiffres">
  <div class="chiffre"><b>{milliers(total_lues)}</b>lignes lues</div>
  <div class="chiffre"><b>{milliers(total_rejetees)}</b>lignes en quarantaine</div>
  <div class="chiffre"><b>{milliers(total_isolees)}</b>lignes isolées</div>
  <div class="chiffre"><b>{milliers(total_corrections)}</b>valeurs corrigées</div>
</div>
<h2>Par table</h2>{par_table_html}
<h2>Par règle</h2>{par_regle_html}
<h2>Exemples de lignes arrêtées (3 par règle)</h2>{exemples_html}
<h2>Exemples de corrections (3 par règle)</h2>{corrections_html}
</body></html>
"""
