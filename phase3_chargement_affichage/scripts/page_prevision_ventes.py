"""Page 5 : prévision des ventes des 4 semaines à venir (reprise de predic_ventes.py de la V2).

En V3, la prévision est calculée en phase 2 (transformation/prevision.py, un modèle par pharmacie).
Ce script lit son résultat dans la base de la phase 3 et écrit une page avec :
  - la demande prévue de chaque semaine (S+1 à S+4) et les produits dont le stock ne couvre pas la prévision ;
  - un graphique : les 12 dernières semaines puis les 4 semaines prévues, pour tous les produits ou un seul ;
  - le tableau des produits (filtre par texte, catégorie, manque) ;
  - la qualité du modèle face aux méthodes simples, et par catégorie.
Il faut au moins 86 semaines de données : sinon la phase 2 ne fait pas de prévision, et le script le dit.

Un fichier par pharmacie : data/pages_html/prevision_ventes_<pharmacie>.html
Avec --csv, aussi la prévision par produit : data/pages_html/prevision_ventes_<pharmacie>.csv (pour Excel).

Usage (depuis la racine du dépôt, après charger.py) :
  python phase3_chargement_affichage/scripts/page_prevision_ventes.py --ouvrir
  python phase3_chargement_affichage/scripts/page_prevision_ventes.py --pharmacie PH0002 --csv --ouvrir
  python phase3_chargement_affichage/scripts/page_prevision_ventes.py --toutes
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # dossier de la phase 3 (pages_html)

from affichage.tableaux import csv_pour_excel, tableau_de_lignes  # noqa: E402
from pages_html import calculs, rendu  # noqa: E402
from pages_html.options import (ErreurDeChoix, TABLES_PREVISION, ajouter_options_communes,  # noqa: E402
                                ouvrir_base, verifier_tables)


def generer(connexion, code_pharmacie: str, sortie: Path, avec_csv: bool = False, afficher=print) -> list[Path]:
    """Écrit la page (et le CSV si demandé) d'une pharmacie ; renvoie les chemins écrits."""
    prevision = calculs.prevision_des_ventes(connexion, code_pharmacie)
    if not prevision["disponible"]:
        raise ErreurDeChoix(f"pas de prévision pour {code_pharmacie} : il faut au moins 86 semaines de données "
                            "(56 d'historique, 26 de test, 4 à prévoir)")
    modele = next(ligne for ligne in prevision["evaluation"]
                  if ligne["methode"] == calculs.METHODE_MODELE and ligne["horizon"] == "tous")
    afficher(f"Prévision du {prevision['semaines_prevues'][0]} au {prevision['semaines_prevues'][-1]} · "
             f"{len(prevision['produits'])} produits · erreur du modèle (WAPE) {modele['wape_pourcent']:.1f} %")
    for rang, semaine in enumerate(prevision["semaines_prevues"]):
        total = sum(produit["demande_prevue"][rang] or 0 for produit in prevision["produits"])
        afficher(f"  S+{rang + 1} (semaine du {semaine}) : {total:,.0f} unités prévues")
    avec_manque = [produit for produit in prevision["produits"] if produit["manque_estime"] > 0]
    afficher(f"  {len(avec_manque)} produits dont le stock + les en-cours ne couvrent pas la prévision")

    chemins = [rendu.page_prevision_ventes(prevision, calculs.nom_de_la_pharmacie(connexion, code_pharmacie),
                                           sortie / f"prevision_ventes_{code_pharmacie}.html")]
    if avec_csv:
        # Une ligne par produit, une colonne par semaine prévue.
        lignes = [{"code_produit": produit["code_produit"], "libelle": produit["libelle"], "categorie": produit["categorie"],
                   "moyenne_4_semaines": produit["moyenne_4_semaines"],
                   **{f"prevu_{semaine}": valeur for semaine, valeur in zip(prevision["semaines_prevues"], produit["demande_prevue"])},
                   "prevu_4_semaines": produit["demande_prevue_4_semaines"], "stock_fin": produit["stock_fin"],
                   "en_cours_fournisseur": produit["en_cours_fournisseur"], "manque_estime": produit["manque_estime"]}
                  for produit in prevision["produits"]]
        chemin_csv = sortie / f"prevision_ventes_{code_pharmacie}.csv"
        chemin_csv.write_bytes(csv_pour_excel(tableau_de_lignes(lignes)))
        chemins.append(chemin_csv)
    for chemin in chemins:
        afficher(f"Fichier : {chemin}")
    return chemins


def main(arguments: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    analyseur.add_argument("--toutes", action="store_true", help="une page pour chaque pharmacie (sauf la pharmacie test)")
    analyseur.add_argument("--csv", action="store_true", help="écrit aussi la prévision par produit en CSV")
    ajouter_options_communes(analyseur)
    options = analyseur.parse_args(arguments)

    try:
        connexion = ouvrir_base(options.base)
        verifier_tables(connexion, TABLES_PREVISION)
        if options.toutes:
            liste = calculs.pharmacies(connexion)
            codes = list(liste.filter(~pl.col("est_pharmacie_test"))["code_pharmacie"])
        else:
            codes = [options.pharmacie or calculs.pharmacie_par_defaut(connexion)]
        pages = []
        for code_pharmacie in codes:
            if not calculs.pharmacie_existe(connexion, code_pharmacie):
                raise ErreurDeChoix(f"pharmacie inconnue : {code_pharmacie}")
            print(f"Pharmacie : {calculs.nom_de_la_pharmacie(connexion, code_pharmacie)}")
            pages.append(generer(connexion, code_pharmacie, options.sortie, options.csv)[0])
    except ErreurDeChoix as erreur:
        print(f"Erreur : {erreur}")
        return 1
    if options.ouvrir:
        for chemin in pages:
            rendu.ouvrir(chemin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
