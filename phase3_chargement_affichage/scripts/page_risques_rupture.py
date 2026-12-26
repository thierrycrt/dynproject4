"""Page 4 : risque de rupture de stock à 15, 30 et 60 jours (reprise de risque_rupture.py et generer_tuile.py de la V2).

En V3, la simulation est faite en phase 2 (transformation/risque_rupture.py, 1 000 scénarios par produit).
Ce script lit son résultat dans la base de la phase 3 et écrit une page avec :
les compteurs, la tuile « Couverture produits à risque », le tableau des produits les plus à risque et la méthode.
L'horizon, le niveau de risque et le nombre de produits se choisissent dans la page.
Seuls les produits encore en stock sont pris en compte : ceux déjà en rupture ne sont ni comptés ni affichés.

Un fichier par pharmacie : data/pages_html/risques_rupture_<pharmacie>.html
Avec --csv, aussi la liste complète : data/pages_html/risques_rupture_<pharmacie>.csv (comme la V2, pour Excel).

Usage (depuis la racine du dépôt, après charger.py) :
  python phase3_chargement_affichage/scripts/page_risques_rupture.py --ouvrir
  python phase3_chargement_affichage/scripts/page_risques_rupture.py --pharmacie PH0002 --tuile 8 --csv --ouvrir
  python phase3_chargement_affichage/scripts/page_risques_rupture.py --toutes
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # dossier de la phase 3 (pages_html)

from affichage.tableaux import csv_pour_excel, tableau_de_lignes  # noqa: E402
from pages_html import calculs, rendu  # noqa: E402
from pages_html.options import (ErreurDeChoix, TABLES_RISQUE_RUPTURE, ajouter_options_communes,  # noqa: E402
                                ouvrir_base, verifier_tables)

HORIZON_RESUME = 15     # horizon du résumé affiché dans le terminal (comme la tuile de la V2)


def lignes_de_la_tuile(texte: str) -> int:
    if not texte.isdigit() or not 1 <= int(texte) <= 20:
        raise argparse.ArgumentTypeError("nombre de lignes de la tuile entre 1 et 20")
    return int(texte)


def generer(connexion, code_pharmacie: str, sortie: Path, nombre_lignes_tuile: int = 5, avec_csv: bool = False,
            afficher=print) -> list[Path]:
    """Écrit la page (et le CSV si demandé) d'une pharmacie ; renvoie les chemins écrits."""
    risques = calculs.risques_rupture_de_la_pharmacie(connexion, code_pharmacie)
    if not risques["compteurs"]:
        raise ErreurDeChoix(f"pas de calcul de risque de rupture pour {code_pharmacie} (relancer la phase 2)")
    compteurs = risques["compteurs"]
    afficher(f"Calcul du {str(compteurs['date_calcul'])[:10]} · {compteurs['produits_simules']} produits en stock simulés")
    for horizon in calculs.HORIZONS_RUPTURE:
        afficher(f"  à {horizon:>2} jours : {compteurs[f'rupture_probable_{horizon}j']:>4} probables, "
                 f"{compteurs[f'a_surveiller_{horizon}j']:>4} à surveiller")
    for produit in calculs.selection_tuile(risques["produits"], HORIZON_RESUME, nombre_lignes_tuile):
        afficher(f"  {produit['code_produit']} {produit['libelle'][:30]:<30} couverture "
                 f"{produit['couverture_jours'] or 0:>5.1f} j  risque {int(produit[f'proba_rupture_{HORIZON_RESUME}j'] * 100)} %")

    chemins = [rendu.page_risques_rupture(risques, nombre_lignes_tuile, calculs.nom_de_la_pharmacie(connexion, code_pharmacie),
                                          sortie / f"risques_rupture_{code_pharmacie}.html")]
    if avec_csv:
        chemin_csv = sortie / f"risques_rupture_{code_pharmacie}.csv"
        chemin_csv.write_bytes(csv_pour_excel(tableau_de_lignes(risques["produits"])))
        chemins.append(chemin_csv)
    for chemin in chemins:
        afficher(f"Fichier : {chemin}")
    return chemins


def main(arguments: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    analyseur.add_argument("--toutes", action="store_true", help="une page pour chaque pharmacie (sauf la pharmacie test)")
    analyseur.add_argument("--tuile", type=lignes_de_la_tuile, default=5, help="lignes de la tuile (défaut : 5, comme la V2)")
    analyseur.add_argument("--csv", action="store_true", help="écrit aussi la liste complète en CSV")
    ajouter_options_communes(analyseur)
    options = analyseur.parse_args(arguments)

    try:
        connexion = ouvrir_base(options.base)
        verifier_tables(connexion, TABLES_RISQUE_RUPTURE)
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
            pages.append(generer(connexion, code_pharmacie, options.sortie, options.tuile, options.csv)[0])
    except ErreurDeChoix as erreur:
        print(f"Erreur : {erreur}")
        return 1
    if options.ouvrir:
        for chemin in pages:
            rendu.ouvrir(chemin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
