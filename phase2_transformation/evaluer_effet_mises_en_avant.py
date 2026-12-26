#!/usr/bin/env python3
"""Compare l'effet estimé des mises en avant (phase 2) à l'effet réel (vérité terrain de la phase 0).

L'effet « réalisé » est ce que la mise en avant a vraiment apporté aux ventes :
ventes pendant la diffusion / ventes qu'on aurait eues sans elle.
Il est un peu plus faible que l'effet « nominal » tiré par la phase 0,
à cause de la montée en puissance des deux premiers jours et des ruptures de stock.

Avec controler_predictions.py, c'est le seul script de la phase 2 à lire _verite_terrain.

Exemple :
    python phase2_transformation/evaluer_effet_mises_en_avant.py --source data/brut --entrepot data/entrepot
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb
import polars as pl

CODES_PHARMACIES_TEST = ("PH0000", "PH9999")


def evaluer(dossier_source: Path, dossier_entrepot: Path) -> pl.DataFrame:
    """Une ligne par groupe (pharmacies réelles / pharmacies test × exposition)."""
    chemin_verite = dossier_source / "_verite_terrain" / "effet_reel_diffusions.csv"
    if not chemin_verite.is_file():
        raise SystemExit(f"Vérité terrain absente : {chemin_verite}")
    verite = pl.read_csv(chemin_verite, separator=";", decimal_comma=True, infer_schema_length=None)
    connexion = duckdb.connect()
    try:
        estimations = connexion.read_parquet(
            str(dossier_entrepot / "analyses" / "analyse_effet_mises_en_avant.parquet")).pl()
    finally:
        connexion.close()
    est_pharmacie_test = pl.col("code_pharmacie").is_in(CODES_PHARMACIES_TEST)
    comparaison = estimations.join(verite, on="code_diffusion").with_columns(
        pl.when(est_pharmacie_test).then(pl.lit("pharmacies test")).otherwise(pl.lit("pharmacies réelles")).alias("groupe"))

    poids = pl.col("demande_sans_diffusion")
    a_une_estimation = pl.col("effet_estime").is_not_null()
    effet_reel_connu = pl.col("effet_reel").filter(a_une_estimation)
    # Pas de corrélation si l'effet réel est le même partout (pharmacies test).
    correlation_possible = (a_une_estimation.sum() > 2) & (effet_reel_connu.n_unique() > 1)
    return comparaison.group_by("groupe", "exposition").agg(
        pl.len().alias("nombre_diffusions"),
        (pl.col("ventes_pendant").sum() / pl.col("ventes_attendues_sans_mise_en_avant").sum())
        .round(3).alias("effet_estime_phase2"),
        (pl.col("quantite_vendue_pendant").sum() / poids.sum()).round(3).alias("effet_realise_verite"),
        ((poids * pl.col("effet_reel")).sum() / poids.sum()).round(3).alias("effet_nominal_verite"),
        pl.when(correlation_possible)
        .then(pl.corr(pl.col("effet_estime").filter(a_une_estimation), effet_reel_connu).round(3))
        .alias("correlation_par_diffusion"),
    ).sort("groupe", "exposition").with_columns(
        (100 * (pl.col("effet_estime_phase2") / pl.col("effet_realise_verite") - 1)).round(1)
        .alias("ecart_relatif_pourcent"))


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lecteur.add_argument("--source", type=Path, required=True, help="jeu de la phase 0 (avec _verite_terrain)")
    lecteur.add_argument("--entrepot", type=Path, required=True, help="dossier de sortie de la phase 2")
    options = lecteur.parse_args(arguments)
    resultat = evaluer(options.source, options.entrepot)
    resultat.write_csv(options.entrepot / "evaluation_effet_mises_en_avant.csv", separator=";", decimal_comma=True)
    with pl.Config(tbl_formatting="ASCII_MARKDOWN", tbl_rows=-1, tbl_cols=-1, tbl_width_chars=1000,
                   tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True):
        print(resultat)
    return 0


if __name__ == "__main__":
    sys.exit(main())
