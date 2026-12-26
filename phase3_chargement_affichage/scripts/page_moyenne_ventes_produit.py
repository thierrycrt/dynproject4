"""Page 1 : moyenne des ventes d'un produit (reprise de moy_ventes_produit.py de la V2).

La page montre les indicateurs clés, les ventes semaine par semaine (bandes de mise en avant
et référence sans mise en avant), les ventes par mois, le tableau des mises en avant
et des points d'attention. Le détail s'affiche au survol de la souris.

Un fichier par produit : data/pages_html/moyenne_ventes_<produit>_<pharmacie>.html

Usage (depuis la racine du dépôt, après charger.py) :
  python phase3_chargement_affichage/scripts/page_moyenne_ventes_produit.py --ouvrir
  python phase3_chargement_affichage/scripts/page_moyenne_ventes_produit.py --pharmacie PH0002 --produit PARA0013 --ouvrir
  python phase3_chargement_affichage/scripts/page_moyenne_ventes_produit.py --pharmacie PH0003 --produits PARA0005 PARA0060 --semaines 104
  python phase3_chargement_affichage/scripts/page_moyenne_ventes_produit.py --liste        (produits les plus mis en avant)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # dossier de la phase 3 (pages_html)

from affichage.tableaux import afficher_en_entier  # noqa: E402
from pages_html import calculs, rendu  # noqa: E402
from pages_html.options import (ErreurDeChoix, TABLES_MISES_EN_AVANT, ajouter_options_communes,  # noqa: E402
                                code_valide, nombre_de_semaines, ouvrir_base, verifier_tables)


def generer(connexion, code_pharmacie: str, codes_produits: list[str], nombre_semaines: int, sortie: Path,
            afficher=print) -> list[Path]:
    """Écrit une page par produit et renvoie leurs chemins."""
    nom_pharmacie = calculs.nom_de_la_pharmacie(connexion, code_pharmacie)
    chemins = []
    for code_produit in codes_produits:
        if not calculs.produit_existe(connexion, code_pharmacie, code_produit):
            afficher(f"Ignoré : {code_produit} n'est pas dans l'assortiment de {code_pharmacie}")
            continue
        fiche = calculs.fiche_produit(connexion, code_pharmacie, code_produit, nombre_semaines)
        chemin = rendu.page_moyenne_ventes_produit(
            fiche, nom_pharmacie, sortie / f"moyenne_ventes_{code_produit}_{code_pharmacie}.html")
        chiffres = fiche["indicateurs"]
        afficher(f"{code_produit} {fiche['produit']['libelle']} : {chiffres['quantite_vendue']} unités, "
                 f"{chiffres['nombre_diffusions']} mises en avant, écart vs référence "
                 f"{chiffres['ecart_reference_pourcent'] if chiffres['ecart_reference_pourcent'] is not None else '—'} %"
                 f"\n  Page : {chemin}")
        chemins.append(chemin)
    return chemins


def main(arguments: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    groupe = analyseur.add_mutually_exclusive_group()
    groupe.add_argument("--produit", type=code_valide, help="code produit (défaut : le plus mis en avant)")
    groupe.add_argument("--produits", type=code_valide, nargs="+", help="plusieurs codes : une page par produit")
    groupe.add_argument("--liste", action="store_true", help="affiche les 20 produits les plus mis en avant et s'arrête")
    analyseur.add_argument("--semaines", type=nombre_de_semaines, default=52, help="semaines affichées (défaut : 52)")
    ajouter_options_communes(analyseur)
    options = analyseur.parse_args(arguments)

    try:
        connexion = ouvrir_base(options.base)
        verifier_tables(connexion, TABLES_MISES_EN_AVANT)
        code_pharmacie = options.pharmacie or calculs.pharmacie_par_defaut(connexion)
        if not calculs.pharmacie_existe(connexion, code_pharmacie):
            raise ErreurDeChoix(f"pharmacie inconnue : {code_pharmacie}")
        print(f"Pharmacie : {calculs.nom_de_la_pharmacie(connexion, code_pharmacie)}")
        if options.liste:
            afficher_en_entier(calculs.produits_de_la_pharmacie(connexion, code_pharmacie, None, 20))
            return 0
        codes = options.produits or [options.produit or calculs.produit_le_plus_mis_en_avant(connexion, code_pharmacie)]
        chemins = generer(connexion, code_pharmacie, codes, options.semaines, options.sortie)
    except ErreurDeChoix as erreur:
        print(f"Erreur : {erreur}")
        return 1
    if options.ouvrir:
        for chemin in chemins:
            rendu.ouvrir(chemin)
    return 0 if chemins else 1


if __name__ == "__main__":
    sys.exit(main())
