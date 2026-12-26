#!/usr/bin/env python3
"""Note les prévisions de la phase 2 sur les deux pharmacies test de la phase 0.

PH0000 est totalement fixe : la prévision doit tomber juste.
PH9999 a des variations connues : la prévision doit les retrouver.

| Code | Vérification |
|---|---|
| P01 | erreur du modèle sur les 26 semaines cachées, sous le seuil |
| P02 | erreur sur les 4 semaines après la fin des données, sous le seuil |
| P03 | effet mesuré : ×2 en tête de gondole, ×1,5 en vitrine |
| P04 | PH0000 : aucune rupture probable |
| P05 | PH9999 : chaque produit en risque de rupture est annoncé à 15 jours |
| P06 | PH9999 : les ruptures en cours sont comptées, et aucun autre produit n'est annoncé en risque |

Le script lit la vérité terrain et les résultats de la phase 2. Il n'écrit rien.
Code retour 0 si tout est bon, 1 si un contrôle échoue.

Exemple :
    python phase2_transformation/controler_predictions.py --source data/brut --entrepot data/entrepot
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import duckdb
import polars as pl

PHARMACIE_FIXE = "PH0000"
PHARMACIE_VARIABLE = "PH9999"
# Erreur maximale acceptée (WAPE : somme des erreurs / somme des ventes), en pourcent.
ERREUR_MAXIMALE_POURCENT = {PHARMACIE_FIXE: 1.0, PHARMACIE_VARIABLE: 10.0}
EFFETS_ATTENDUS = {"TETE_DE_GONDOLE": 2.0, "VITRINE_SEULE": 1.5}
ECART_MAXIMAL_EFFET_POURCENT = 5.0
# Produits de PH9999 qui n'auront plus de stock quelques jours après la fin des données.
EFFETS_RUPTURE_PROCHE = ("COMMANDE_OUBLIEE", "LIVRAISONS_PERDUES")
# Produits de PH9999 sans stock à la fin des données.
EFFETS_RUPTURE = ("RUPTURE_EN_COURS", "RUPTURE_PAR_OUBLI")
# À partir de cette probabilité, la phase 2 parle de rupture « probable ».
SEUIL_RUPTURE_PROBABLE = 0.50
# À partir de cette probabilité, elle parle de produit « à surveiller ».
SEUIL_A_SURVEILLER = 0.20
FICHIER_DEMANDE_ATTENDUE = Path("_verite_terrain") / "demande_attendue_pharmacies_test.csv"


@dataclass(frozen=True)
class Resultat:
    """Le résultat d'un contrôle."""
    code: str
    est_reussi: bool
    message: str


def lire_analyse(dossier_entrepot: Path, nom_table: str) -> pl.DataFrame:
    """Lit une table d'analyse de la phase 2, seulement pour les pharmacies test."""
    fichier = dossier_entrepot / "analyses" / f"{nom_table}.parquet"
    if not fichier.is_file():
        raise SystemExit(f"Résultat de la phase 2 absent : {fichier}")
    connexion = duckdb.connect()
    try:
        return connexion.read_parquet(str(fichier)).filter(
            f"code_pharmacie IN ('{PHARMACIE_FIXE}', '{PHARMACIE_VARIABLE}')").pl()
    finally:
        connexion.close()


def lire_demande_attendue(dossier_source: Path) -> pl.DataFrame:
    fichier = dossier_source / FICHIER_DEMANDE_ATTENDUE
    if not fichier.is_file():
        raise SystemExit(f"Vérité terrain absente : {fichier}. Reconstruire le jeu avec la nouvelle phase 0.")
    return pl.read_csv(fichier, separator=";", decimal_comma=True, try_parse_dates=True, infer_schema_length=None)


def controler_semaines_cachees(evaluation: pl.DataFrame) -> list[Resultat]:
    """P01 : erreur du modèle sur les semaines qu'il n'a pas vues."""
    resultats = []
    for code_pharmacie, seuil in ERREUR_MAXIMALE_POURCENT.items():
        lignes = evaluation.filter(code_pharmacie=code_pharmacie, methode="modèle", horizon="tous")
        if lignes.is_empty():
            resultats.append(Resultat("P01", False, f"{code_pharmacie} : aucune prévision (il faut 86 semaines de données)"))
            continue
        erreur = lignes["wape_pourcent"][0]
        resultats.append(Resultat("P01", erreur <= seuil,
                                  f"{code_pharmacie} : erreur {erreur:.2f} % sur les semaines cachées (maximum {seuil:g} %)"))
    return resultats


def controler_semaines_a_venir(previsions: pl.DataFrame, demande_attendue: pl.DataFrame) -> list[Resultat]:
    """P02 : prévision des semaines après la fin des données, comparée à la demande exacte."""
    comparaison = previsions.with_columns(pl.col("semaine_cible").cast(pl.Date).alias("semaine")).join(
        demande_attendue, on=["code_pharmacie", "code_produit", "semaine"], how="left")
    resultats = []
    for code_pharmacie, seuil in ERREUR_MAXIMALE_POURCENT.items():
        lignes = comparaison.filter(code_pharmacie=code_pharmacie)
        if lignes.is_empty() or lignes["quantite_attendue"].has_nulls():
            resultats.append(Resultat("P02", False, f"{code_pharmacie} : prévision ou demande attendue absente"))
            continue
        ecarts = (lignes["demande_prevue"] - lignes["quantite_attendue"]).abs()
        erreur = 100 * ecarts.sum() / lignes["quantite_attendue"].sum()
        resultats.append(Resultat("P02", erreur <= seuil,
                                  f"{code_pharmacie} : erreur {erreur:.2f} % sur les semaines à venir (maximum {seuil:g} %)"))
    return resultats


def controler_effets(effets: pl.DataFrame) -> list[Resultat]:
    """P03 : l'effet mesuré des mises en avant est l'effet connu."""
    resultats = []
    for exposition, effet_attendu in EFFETS_ATTENDUS.items():
        lignes = effets.filter(code_pharmacie=PHARMACIE_VARIABLE, exposition=exposition)
        if lignes.is_empty():
            resultats.append(Resultat("P03", False, f"{exposition} : aucune mise en avant mesurée"))
            continue
        effet_mesure = lignes["ventes_pendant"].sum() / lignes["ventes_attendues_sans_mise_en_avant"].sum()
        ecart_pourcent = 100 * abs(effet_mesure / effet_attendu - 1)
        resultats.append(Resultat("P03", ecart_pourcent <= ECART_MAXIMAL_EFFET_POURCENT,
                                  f"{exposition} : effet mesuré ×{effet_mesure:.2f}, attendu ×{effet_attendu:g}"))
    return resultats


def compter_les_risques(risques: pl.DataFrame, seuil: float) -> int:
    """Nombre de produits dont la probabilité de rupture atteint le seuil, à 15, 30 ou 60 jours."""
    probabilites = pl.col("proba_rupture_15j", "proba_rupture_30j", "proba_rupture_60j")
    return len(risques.filter(pl.any_horizontal(probabilites >= seuil)))


def controler_ruptures(risques: pl.DataFrame, synthese: pl.DataFrame, demande_attendue: pl.DataFrame) -> list[Resultat]:
    """P04 à P06 : pas de fausse alerte, et les ruptures connues de PH9999 sont toutes trouvées."""
    risques_fixes = risques.filter(code_pharmacie=PHARMACIE_FIXE)
    fausses_alertes = compter_les_risques(risques_fixes, SEUIL_RUPTURE_PROBABLE)
    resultats = [Resultat("P04", len(risques_fixes) > 0 and fausses_alertes == 0,
                          f"{PHARMACIE_FIXE} : {fausses_alertes} fausse(s) rupture(s) probable(s) "
                          f"sur {len(risques_fixes)} produits")]
    codes_rupture_proche = sorted(set(
        demande_attendue.filter(pl.col("effet").is_in(EFFETS_RUPTURE_PROCHE))["code_produit"]))
    risques_variables = risques.filter(code_pharmacie=PHARMACIE_VARIABLE)
    probabilites_a_15_jours = dict(risques_variables.select("code_produit", "proba_rupture_15j").iter_rows())
    if not codes_rupture_proche:
        resultats.append(Resultat("P05", False, f"{PHARMACIE_VARIABLE} : aucun produit en risque dans la vérité terrain"))
    for code_produit in codes_rupture_proche:
        if code_produit not in probabilites_a_15_jours:
            resultats.append(Resultat("P05", False, f"{code_produit} : absent du calcul de risque"))
            continue
        probabilite = probabilites_a_15_jours[code_produit]
        resultats.append(Resultat("P05", probabilite >= SEUIL_RUPTURE_PROBABLE,
                                  f"{code_produit} : rupture proche, annoncée à {100 * probabilite:.0f} % "
                                  f"(minimum {100 * SEUIL_RUPTURE_PROBABLE:.0f} %)"))
    nombre_ruptures_attendu = demande_attendue.filter(pl.col("effet").is_in(EFFETS_RUPTURE))["code_produit"].n_unique()
    nombre_ruptures = synthese.filter(code_pharmacie=PHARMACIE_VARIABLE)["ruptures_actuelles"].sum()
    autres_produits = risques_variables.filter(~pl.col("code_produit").is_in(codes_rupture_proche))
    nombre_en_trop = compter_les_risques(autres_produits, SEUIL_A_SURVEILLER)
    resultats.append(Resultat("P06", nombre_ruptures == nombre_ruptures_attendu and nombre_en_trop == 0,
                              f"{PHARMACIE_VARIABLE} : {nombre_ruptures} produits en rupture (attendu "
                              f"{nombre_ruptures_attendu}), {nombre_en_trop} autre(s) produit(s) annoncé(s) en risque"))
    return resultats


def controler(dossier_source: Path, dossier_entrepot: Path) -> list[Resultat]:
    """Lance tous les contrôles."""
    demande_attendue = lire_demande_attendue(dossier_source)
    return [
        *controler_semaines_cachees(lire_analyse(dossier_entrepot, "analyse_prevision_evaluation")),
        *controler_semaines_a_venir(lire_analyse(dossier_entrepot, "analyse_prevision_ventes"), demande_attendue),
        *controler_effets(lire_analyse(dossier_entrepot, "analyse_effet_mises_en_avant")),
        *controler_ruptures(lire_analyse(dossier_entrepot, "analyse_risque_rupture"),
                            lire_analyse(dossier_entrepot, "analyse_risque_rupture_synthese"), demande_attendue),
    ]


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lecteur.add_argument("--source", type=Path, required=True, help="jeu de la phase 0 (avec _verite_terrain)")
    lecteur.add_argument("--entrepot", type=Path, required=True, help="dossier de sortie de la phase 2")
    options = lecteur.parse_args(arguments)
    resultats = controler(options.source, options.entrepot)
    for resultat in resultats:
        print("OK    " if resultat.est_reussi else "ÉCHEC ", resultat.code, resultat.message)
    nombre_echecs = sum(not resultat.est_reussi for resultat in resultats)
    print("Tous les contrôles sont bons." if nombre_echecs == 0 else f"{nombre_echecs} contrôle(s) en échec.")
    return 0 if nombre_echecs == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
