#!/usr/bin/env python3
"""Évalue la phase 1 avec la vérité terrain de la phase 0.

Pour chaque erreur injectée, on regarde ce que la phase 1 en a fait
(rejetée, isolée, corrigée ou gardée) et on compare à l'action attendue.
On compte aussi les « fausses alertes » : lignes arrêtées alors qu'elles n'avaient pas d'erreur.

Ce script est le seul à lire _verite_terrain : la phase 1 elle-même ne la lit jamais.

Exemple :
    python phase1_extraction_controle/evaluer_controles.py --source data/brut_erreurs --controle data/controle_erreurs
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import polars as pl

ACTION_DU_STATUT = {"REJETE": "REJETER", "ISOLE": "ISOLER", "CORRIGE": "CORRIGER", "GARDE": "GARDER"}
COLONNES_COMPAREES = ["fichier_source", "ligne_source", "regle"]


def lire_csv_en_texte(chemin: Path) -> pl.DataFrame:
    """Lit un CSV sans deviner les types : tout reste en texte, une case vide donne un texte vide."""
    return pl.read_csv(chemin, separator=";", infer_schema=False).fill_null("")


def lire_dossier(dossier: Path) -> pl.DataFrame:
    """Assemble les CSV d'un dossier (quarantaine/ ou isoles/) : fichier source + texte de la ligne + règle."""
    morceaux = [lire_csv_en_texte(fichier).select(COLONNES_COMPAREES)
                for fichier in sorted(dossier.glob("*.csv"))] if dossier.is_dir() else []
    return pl.concat(morceaux) if morceaux else pl.DataFrame(schema={nom: pl.String for nom in COLONNES_COMPAREES})


def regle_par_ligne(lignes: pl.DataFrame) -> dict[tuple[str, str], str]:
    """{(fichier source, texte de la ligne): règle}."""
    return {(fichier, ligne): regle for fichier, ligne, regle in lignes.select(COLONNES_COMPAREES).iter_rows()}


def evaluer(dossier_source: Path, dossier_controle: Path) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Renvoie (évaluation par type d'erreur, fausses alertes par règle)."""
    chemin_journal = dossier_source / "_verite_terrain" / "erreurs_injectees.csv"
    if not chemin_journal.is_file():
        raise SystemExit("Pas de journal d'erreurs : ce jeu a été construit sans --erreurs.")
    journal = lire_csv_en_texte(chemin_journal)

    quarantaine = lire_dossier(dossier_controle / "quarantaine")
    isolees = lire_dossier(dossier_controle / "isoles")
    corrections = lire_csv_en_texte(dossier_controle / "corrections.csv")
    regle_rejet = regle_par_ligne(quarantaine)
    regle_isolement = regle_par_ligne(isolees)
    regle_correction = regle_par_ligne(corrections)

    statuts, regles = [], []
    for cle in journal.select("fichier", "ligne_injectee").iter_rows():
        if cle in regle_rejet:
            statuts.append("REJETE"); regles.append(regle_rejet[cle])
        elif cle in regle_isolement:
            statuts.append("ISOLE"); regles.append(regle_isolement[cle])
        elif cle in regle_correction:
            statuts.append("CORRIGE"); regles.append(regle_correction[cle])
        else:
            statuts.append("GARDE"); regles.append("")
    journal = journal.with_columns(
        pl.Series("regle_phase1", regles, dtype=pl.String),
        (pl.Series([ACTION_DU_STATUT[statut] for statut in statuts], dtype=pl.String) == pl.col("action_attendue"))
        .alias("bien_traitee"))

    types_d_erreur = ["famille", "type_erreur", "action_attendue"]
    # Les règles vues sont écrites une fois chacune, dans l'ordre alphabétique, séparées par un espace.
    regles_vues = pl.col("regle_phase1").filter(pl.col("regle_phase1") != "").unique().sort().str.join(" ")
    par_type = journal.group_by(types_d_erreur).agg(
        pl.len().cast(pl.Int64).alias("nombre"),
        pl.col("bien_traitee").sum().cast(pl.Int64).alias("bien_traitees"),
        regles_vues.alias("regles_phase1"),
    ).sort(types_d_erreur).with_columns(
        (100 * pl.col("bien_traitees") / pl.col("nombre")).round(1).alias("taux_pourcent"))

    # Fausses alertes : lignes arrêtées ou corrigées qui ne viennent d'aucune erreur injectée.
    lignes_abimees = set(journal.select("fichier", "ligne_injectee").iter_rows())
    arretees = pl.concat([quarantaine, isolees, corrections.select(COLONNES_COMPAREES)])
    est_fausse_alerte = [cle not in lignes_abimees for cle in arretees.select("fichier_source", "ligne_source").iter_rows()]
    fausses = arretees.filter(pl.Series(est_fausse_alerte, dtype=pl.Boolean))
    fausses_alertes = fausses.group_by("regle").agg(pl.len().alias("nombre")).sort("regle")
    return par_type, fausses_alertes


def afficher_en_entier(tableau: pl.DataFrame) -> None:
    """Affiche toutes les lignes et toutes les colonnes d'un tableau dans le terminal."""
    with pl.Config(tbl_formatting="ASCII_MARKDOWN", tbl_rows=-1, tbl_cols=-1, tbl_width_chars=1000,
                   fmt_str_lengths=200, tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True):
        print(tableau)


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lecteur.add_argument("--source", type=Path, required=True, help="jeu de la phase 0 construit avec --erreurs")
    lecteur.add_argument("--controle", type=Path, required=True, help="dossier de sortie de la phase 1")
    options = lecteur.parse_args(arguments)
    par_type, fausses_alertes = evaluer(options.source, options.controle)
    # Une case sans règle est écrite vide, sans guillemets.
    par_type.with_columns(pl.col("regles_phase1").replace("", None)).write_csv(
        options.controle / "evaluation_verite_terrain.csv", separator=";")
    afficher_en_entier(par_type)
    total, bien = par_type["nombre"].sum(), par_type["bien_traitees"].sum()
    print(f"\nErreurs bien traitées : {bien} / {total} ({100 * bien / max(total, 1):.1f} %)")
    print(f"Fausses alertes : {fausses_alertes["nombre"].sum()}")
    if len(fausses_alertes):
        afficher_en_entier(fausses_alertes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
