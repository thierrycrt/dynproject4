"""Tuile « Couverture produits à risque » de la V2 (generer_tuile.py), adaptée à la V3.

En V3 :
  - le risque est calculé en phase 2 (transformation/risque_rupture.py) et chargé dans la base ;
  - la sélection des produits est dans pages_html/calculs.py (selection_tuile, règle de la V2) ;
  - ce module range la sélection dans le dictionnaire « tuile » et la met en page avec le modèle
    affichage/modeles/tuile.html.j2 (repris de la V2) ;
  - le tableau de bord l'affiche avec st.html (sans JavaScript).
La tuile ne prend en compte que les produits encore en stock : ceux déjà en rupture ne sont ni comptés ni affichés.
"""
from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from affichage.graphiques import COULEURS_RISQUE
from pages_html import calculs

DOSSIER_MODELES = Path(__file__).resolve().parent / "modeles"
# Autoescape : un libellé contenant du HTML reste du texte.
# Les champs facultatifs (sous-titre, détail, unité…) peuvent manquer, comme dans le modèle de la V2.
ENVIRONNEMENT = Environment(loader=FileSystemLoader(DOSSIER_MODELES), autoescape=select_autoescape(["html", "j2"]))
# Seules couleurs acceptées dans la tuile : « #rrggbb » (elles viennent du code, jamais des données).
FORMAT_COULEUR = re.compile(r"#[0-9a-fA-F]{6}")
NOMBRE_LIGNES_PAR_DEFAUT = 5      # comme la tuile de la V2


def donnees_tuile_rupture(risques: dict, horizon: int, nombre_lignes: int = NOMBRE_LIGNES_PAR_DEFAUT,
                          nom_pharmacie: str = "") -> dict:
    """risques = calculs.risques_rupture_de_la_pharmacie(...) ; renvoie le dictionnaire « tuile » du modèle."""
    compteurs = risques["compteurs"]
    lignes = []
    for produit in calculs.selection_tuile(risques["produits"], horizon, nombre_lignes):
        probabilite = int(produit[f"proba_rupture_{horizon}j"] * 100)      # tronqué comme en V2 : 99,5 % -> 99 %
        jours = produit["couverture_jours"]
        lignes.append({
            "libelle": produit["libelle"],
            "detail": f"{produit['code_produit']} · {probabilite} %",
            "valeur": "0" if jours is None or jours < 1 else f"{jours:.0f}",
            "unite": "j",
            "couleur": COULEURS_RISQUE[produit[f"risque_{horizon}j"]],
            "infobulle": (f"Stock {produit['stock_actuel']} · en-cours {produit['en_cours_fournisseur']} · "
                          f"risque {probabilite} % à {horizon} j"),
        })
    date_calcul = compteurs["date_calcul"].strftime("%d/%m/%Y")
    return {
        "titre": "Couverture produits à risque" + (f" — {nom_pharmacie}" if nom_pharmacie else ""),
        "sous_titre": (f"Jours de stock restants · risque à {horizon} j · calcul du {date_calcul} · "
                       f"{compteurs[f'rupture_probable_{horizon}j']} probable(s), "
                       f"{compteurs[f'a_surveiller_{horizon}j']} à surveiller"),
        "lignes": lignes,
        "legende": [{"libelle": niveau, "couleur": couleur} for niveau, couleur in COULEURS_RISQUE.items()],
    }


def html_tuile(tuile: dict) -> str:
    """Met la tuile en page avec le modèle de la V2 ; refuse une couleur qui ne serait pas « #rrggbb »."""
    couleurs = [ligne["couleur"] for ligne in tuile["lignes"] if ligne.get("couleur")]
    couleurs += [element["couleur"] for element in tuile.get("legende", [])]
    for couleur in couleurs:
        if not FORMAT_COULEUR.fullmatch(couleur):
            raise ValueError(f"couleur refusée dans la tuile : {couleur!r}")
    return ENVIRONNEMENT.get_template("tuile.html.j2").render(tuile=tuile)
