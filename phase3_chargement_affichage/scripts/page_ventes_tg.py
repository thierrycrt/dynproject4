"""Page 2 : ventes d'une tête de gondole ou d'une vitrine (reprise de moy_fiche_emplacement.py de la V2).

La page montre tous les produits passés sur l'emplacement : indicateurs cumulés, barres par produit
(vendu et référence sans mise en avant), occupation semaine par semaine, tableau des mises en avant
et points d'attention.

Un fichier par emplacement : data/pages_html/ventes_tg_<emplacement>_<pharmacie>.html

Usage (depuis la racine du dépôt, après charger.py) :
  python phase3_chargement_affichage/scripts/page_ventes_tg.py --liste                       (emplacements de la pharmacie)
  python phase3_chargement_affichage/scripts/page_ventes_tg.py --pharmacie PH0002 --emplacement PH0002-TG03 --ouvrir
  python phase3_chargement_affichage/scripts/page_ventes_tg.py --pharmacie PH0003 --tous     (une page par emplacement)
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


def generer(connexion, code_pharmacie: str, codes_emplacements: list[str], nombre_semaines: int, sortie: Path,
            afficher=print) -> list[Path]:
    """Écrit une page par emplacement et renvoie leurs chemins."""
    nom_pharmacie = calculs.nom_de_la_pharmacie(connexion, code_pharmacie)
    chemins = []
    for code_emplacement in codes_emplacements:
        if not calculs.emplacement_existe(connexion, code_pharmacie, code_emplacement):
            afficher(f"Ignoré : {code_emplacement} n'est pas un emplacement de {code_pharmacie}")
            continue
        fiche = calculs.fiche_emplacement(connexion, code_pharmacie, code_emplacement, nombre_semaines)
        chemin = rendu.page_ventes_tg(fiche, nombre_semaines, nom_pharmacie,
                                      sortie / f"ventes_tg_{code_emplacement}_{code_pharmacie}.html")
        chiffres = fiche["indicateurs"]
        afficher(f"{code_emplacement} {fiche['emplacement']['libelle']} : {chiffres['nombre_produits']} produits, "
                 f"{chiffres['nombre_diffusions']} mises en avant, occupation {chiffres['taux_occupation_pourcent']} %, "
                 f"{chiffres['quantite_vendue']} unités\n  Page : {chemin}")
        chemins.append(chemin)
    return chemins


def main(arguments: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    groupe = analyseur.add_mutually_exclusive_group()
    groupe.add_argument("--emplacement", type=code_valide, help="code de l'emplacement (défaut : le plus utilisé)")
    groupe.add_argument("--emplacements", type=code_valide, nargs="+", help="plusieurs codes : une page par emplacement")
    groupe.add_argument("--tous", action="store_true", help="une page pour chaque emplacement de la pharmacie")
    groupe.add_argument("--liste", action="store_true", help="affiche les emplacements et s'arrête")
    analyseur.add_argument("--semaines", type=nombre_de_semaines, default=52, help="semaines analysées (défaut : 52)")
    ajouter_options_communes(analyseur)
    options = analyseur.parse_args(arguments)

    try:
        connexion = ouvrir_base(options.base)
        verifier_tables(connexion, TABLES_MISES_EN_AVANT)
        code_pharmacie = options.pharmacie or calculs.pharmacie_par_defaut(connexion)
        if not calculs.pharmacie_existe(connexion, code_pharmacie):
            raise ErreurDeChoix(f"pharmacie inconnue : {code_pharmacie}")
        print(f"Pharmacie : {calculs.nom_de_la_pharmacie(connexion, code_pharmacie)}")
        emplacements = calculs.emplacements_de_la_pharmacie(connexion, code_pharmacie)
        if options.liste:
            afficher_en_entier(emplacements)
            return 0
        if options.tous:
            codes = list(emplacements["code_emplacement"])
        elif options.emplacements or options.emplacement:
            codes = options.emplacements or [options.emplacement]
        else:   # par défaut : l'emplacement qui a le plus de mises en avant
            codes = [emplacements.sort("nombre_diffusions", descending=True, maintain_order=True)["code_emplacement"][0]]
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
