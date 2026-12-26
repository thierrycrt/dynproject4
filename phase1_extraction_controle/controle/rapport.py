"""Résumé et rapport qualité HTML de la phase 1.

Le rapport est un fichier HTML autonome : pas de script, pas de lien externe.
Tout texte venant des données est échappé avant d'être écrit.
"""
from __future__ import annotations

import datetime as dt
import html
from pathlib import Path

import duckdb
import polars as pl

from .regles import ISOLE, PROPRE, REJETE
from .traitement import ControleTable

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


def compter_par_regle(connexion: duckdb.DuckDBPyConnection, controle: ControleTable) -> pl.DataFrame:
    """Nombre de lignes d'une table, par statut et par règle."""
    return connexion.sql(f"""
        SELECT statut, regle, COUNT(*) AS nombre_lignes
        FROM {controle.vue}
        GROUP BY statut, regle
        ORDER BY statut, regle""").pl()


def nombre_de_lignes_par_statut(comptes: pl.DataFrame) -> dict[str, int]:
    """{statut: nombre de lignes}, à partir du résultat de compter_par_regle."""
    return dict(comptes.group_by("statut").agg(pl.col("nombre_lignes").sum()).iter_rows())


def resumer(connexion: duckdb.DuckDBPyConnection,
            comptes_par_table: dict[str, pl.DataFrame]) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Deux tableaux : un résumé par table et un résumé par règle."""
    corrections = connexion.sql("""
        SELECT nom_table AS "table", 'CORRIGE' AS statut, regle, COUNT(*) AS nombre_lignes
        FROM corrections
        GROUP BY nom_table, regle""").pl()
    colonnes_regles = ["table", "statut", "regle", "nombre_lignes"]
    lignes_resume = []
    morceaux_regles = [corrections.select(colonnes_regles)]
    for nom, comptes in comptes_par_table.items():
        nombre_par_statut = nombre_de_lignes_par_statut(comptes)
        nombre_lues = sum(nombre_par_statut.values())
        nombre_rejetees = nombre_par_statut.get(REJETE, 0)
        lignes_resume.append({
            "table": nom, "lignes_lues": nombre_lues, "lignes_propres": nombre_par_statut.get(PROPRE, 0),
            "lignes_isolees": nombre_par_statut.get(ISOLE, 0), "lignes_rejetees": nombre_rejetees,
            "valeurs_corrigees": corrections.filter(pl.col("table") == nom)["nombre_lignes"].sum(),
            "taux_rejet_pourcent": round(100 * nombre_rejetees / max(nombre_lues, 1), 3),
        })
        lignes_arretees = comptes.filter(pl.col("statut") != PROPRE).with_columns(pl.lit(nom).alias("table"))
        morceaux_regles.append(lignes_arretees.select(colonnes_regles))
    par_regle = pl.concat(morceaux_regles).sort(["statut", "regle", "table"]).with_columns(
        pl.col("regle").replace_strict(EXPLICATION_DES_REGLES, default=None, return_dtype=pl.String)
        .alias("explication"))
    return pl.DataFrame(lignes_resume), par_regle


def exemples_de_lignes_arretees(connexion: duckdb.DuckDBPyConnection, controle: ControleTable) -> pl.DataFrame:
    """Les 3 premières lignes arrêtées par chaque règle, pour voir concrètement le problème."""
    return connexion.sql(f"""
        SELECT '{controle.table.nom}' AS "table", regle, fichier_source, numero_ligne_source, detail,
               COALESCE(ligne_source, concat_ws(';', {", ".join(controle.colonnes)})) AS ligne_source
        FROM {controle.vue}
        WHERE statut <> '{PROPRE}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY regle ORDER BY fichier_source, numero_ligne_source) <= 3
        ORDER BY regle, fichier_source, numero_ligne_source""").pl()


def exemples_de_corrections(connexion: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    """Les 3 premières corrections de chaque règle."""
    return connexion.sql("""
        SELECT nom_table AS "table", regle, fichier_source, numero_ligne_source, colonne, valeur_avant, valeur_apres
        FROM corrections
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY regle
            ORDER BY ordre_table, ordre_correction, fichier_source, numero_ligne_source) <= 3
        ORDER BY ordre_table, ordre_correction, fichier_source, numero_ligne_source""").pl()


def tableau_html(contenu: pl.DataFrame) -> str:
    """Tableau HTML dont chaque cellule est échappée. Une valeur absente donne une cellule vide."""
    entete = "".join(f"<th>{html.escape(str(colonne))}</th>" for colonne in contenu.columns)
    corps = "".join("<tr>" + "".join(f"<td>{'' if valeur is None else html.escape(str(valeur))}</td>" for valeur in ligne)
                    + "</tr>" for ligne in contenu.iter_rows())
    return f"<table><thead><tr>{entete}</tr></thead><tbody>{corps}</tbody></table>"


def ecrire_rapport_html(connexion: duckdb.DuckDBPyConnection, chemin: Path, par_table: pl.DataFrame,
                        par_regle: pl.DataFrame, controles: dict[str, ControleTable], date_extraction: dt.date) -> None:
    exemples = [exemples_de_lignes_arretees(connexion, controle) for controle in controles.values()]
    exemples = [exemples_table for exemples_table in exemples if len(exemples_table)]
    corrections = exemples_de_corrections(connexion)
    exemples_html = tableau_html(pl.concat(exemples)) if exemples else "<p>Aucune ligne arrêtée.</p>"
    corrections_html = tableau_html(corrections) if len(corrections) else "<p>Aucune correction.</p>"
    page = construire_page(date_extraction, par_table["lignes_lues"].sum(), par_table["lignes_rejetees"].sum(),
                           par_table["lignes_isolees"].sum(), par_table["valeurs_corrigees"].sum(),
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
