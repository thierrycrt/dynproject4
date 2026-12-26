"""Page 3 : ventes de toutes les têtes de gondole et vitrines d'une pharmacie (reprise de moy_ventes_tgs.py de la V2).

  - Performance globale : évolution du CA, CA additionnel, évolution des volumes, produits en hausse ;
  - Performance par emplacement : mises en avant, gain moyen, CA additionnel, rentabilité (tableau triable) ;
  - Performance mois par mois : CA additionnel empilé par emplacement.
Un sélecteur bascule entre 3, 6, 12 et 24 derniers mois (tout est calculé à l'avance).

Un fichier par pharmacie : data/pages_html/ventes_tg_globales_<pharmacie>.html

Usage (depuis la racine du dépôt, après charger.py) :
  python phase3_chargement_affichage/scripts/page_ventes_tg_globales.py --ouvrir
  python phase3_chargement_affichage/scripts/page_ventes_tg_globales.py --pharmacie PH0002 --ouvrir
  python phase3_chargement_affichage/scripts/page_ventes_tg_globales.py --toutes        (une page par pharmacie)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # dossier de la phase 3 (pages_html)

from pages_html import calculs, rendu  # noqa: E402
from pages_html.options import (ErreurDeChoix, TABLES_MISES_EN_AVANT, ajouter_options_communes,  # noqa: E402
                                ouvrir_base, verifier_tables)

# (libellé affiché, nombre de semaines) ; la période par défaut est 12 mois, comme en V2.
PERIODES = [("3 derniers mois", 13), ("6 derniers mois", 26), ("12 derniers mois", 52), ("24 derniers mois", 104)]
PERIODE_PAR_DEFAUT = 52


def generer(connexion, code_pharmacie: str, sortie: Path, afficher=print) -> Path:
    """Calcule les 4 périodes et écrit la page de la pharmacie."""
    performances = []
    for libelle, nombre_semaines in PERIODES:
        performance = calculs.performance_parc(connexion, code_pharmacie, nombre_semaines)
        performances.append({"libelle": libelle, "nombre_semaines": nombre_semaines, "performance": performance})
        chiffres = performance["indicateurs"]
        evolution = chiffres["evolution_montant_pourcent"]
        afficher(f"{libelle:17} CA additionnel {chiffres['montant_additionnel']:>10,.0f} € "
                 f"({evolution if evolution is not None else '—'} %) · "
                 f"{chiffres['nombre_produits_en_hausse']}/{chiffres['nombre_produits']} produits en hausse · "
                 f"{chiffres['nombre_diffusions']} mises en avant")
    chemin = rendu.page_ventes_tg_globales(performances, PERIODE_PAR_DEFAUT,
                                           calculs.nom_de_la_pharmacie(connexion, code_pharmacie),
                                           sortie / f"ventes_tg_globales_{code_pharmacie}.html")
    afficher(f"Page : {chemin}")
    return chemin


def main(arguments: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    analyseur.add_argument("--toutes", action="store_true", help="une page pour chaque pharmacie (sauf la pharmacie test)")
    ajouter_options_communes(analyseur)
    options = analyseur.parse_args(arguments)

    try:
        connexion = ouvrir_base(options.base)
        verifier_tables(connexion, TABLES_MISES_EN_AVANT)
        if options.toutes:
            liste = calculs.pharmacies(connexion)
            codes = list(liste.filter(~pl.col("est_pharmacie_test"))["code_pharmacie"])
        else:
            codes = [options.pharmacie or calculs.pharmacie_par_defaut(connexion)]
        chemins = []
        for code_pharmacie in codes:
            if not calculs.pharmacie_existe(connexion, code_pharmacie):
                raise ErreurDeChoix(f"pharmacie inconnue : {code_pharmacie}")
            print(f"Pharmacie : {calculs.nom_de_la_pharmacie(connexion, code_pharmacie)}")
            chemins.append(generer(connexion, code_pharmacie, options.sortie))
    except ErreurDeChoix as erreur:
        print(f"Erreur : {erreur}")
        return 1
    if options.ouvrir:
        for chemin in chemins:
            rendu.ouvrir(chemin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
