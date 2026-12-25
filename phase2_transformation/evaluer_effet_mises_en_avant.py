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
import pandas as pd

CODES_PHARMACIES_TEST = ("PH0000", "PH9999")


def evaluer(dossier_source: Path, dossier_entrepot: Path) -> pd.DataFrame:
    """Une ligne par groupe (pharmacies réelles / pharmacies test × exposition)."""
    chemin_verite = dossier_source / "_verite_terrain" / "effet_reel_diffusions.csv"
    if not chemin_verite.is_file():
        raise SystemExit(f"Vérité terrain absente : {chemin_verite}")
    verite = pd.read_csv(chemin_verite, sep=";", decimal=",")
    connexion = duckdb.connect()
    try:
        estimations = connexion.read_parquet(
            str(dossier_entrepot / "analyses" / "analyse_effet_mises_en_avant.parquet")).df()
    finally:
        connexion.close()
    comparaison = estimations.merge(verite, on="code_diffusion", how="inner")
    comparaison["groupe"] = comparaison.code_pharmacie.map(
        lambda code: "pharmacies test" if code in CODES_PHARMACIES_TEST else "pharmacies réelles")

    lignes = []
    for (groupe, exposition), diffusions in comparaison.groupby(["groupe", "exposition"]):
        poids = diffusions.demande_sans_diffusion
        avec_estimation = diffusions[diffusions.effet_estime.notna()]
        lignes.append({
            "groupe": groupe,
            "exposition": exposition,
            "nombre_diffusions": len(diffusions),
            "effet_estime_phase2": round(diffusions.ventes_pendant.sum()
                                         / diffusions.ventes_attendues_sans_mise_en_avant.sum(), 3),
            "effet_realise_verite": round(diffusions.quantite_vendue_pendant.sum() / poids.sum(), 3),
            "effet_nominal_verite": round((poids * diffusions.effet_reel).sum() / poids.sum(), 3),
            # Pas de corrélation si l'effet réel est le même partout (pharmacies test).
            "correlation_par_diffusion": round(avec_estimation.effet_estime.corr(avec_estimation.effet_reel), 3)
            if len(avec_estimation) > 2 and avec_estimation.effet_reel.nunique() > 1 else None,
        })
    resultat = pd.DataFrame(lignes)
    resultat["ecart_relatif_pourcent"] = (100 * (resultat.effet_estime_phase2 / resultat.effet_realise_verite - 1)).round(1)
    return resultat


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lecteur.add_argument("--source", type=Path, required=True, help="jeu de la phase 0 (avec _verite_terrain)")
    lecteur.add_argument("--entrepot", type=Path, required=True, help="dossier de sortie de la phase 2")
    options = lecteur.parse_args(arguments)
    resultat = evaluer(options.source, options.entrepot)
    resultat.to_csv(options.entrepot / "evaluation_effet_mises_en_avant.csv", sep=";", decimal=",", index=False,
                    encoding="utf-8")
    pd.set_option("display.width", 200)
    print(resultat.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
