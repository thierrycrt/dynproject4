"""Transforme les résultats de calculs.py en pages HTML autonomes (aucun calcul ici).

Principe, comme en V2 : un modèle Jinja2 (modeles/*.html.j2) contient la mise en page,
un fichier JavaScript (modeles/*.js) dessine les graphiques.
Python range les chiffres dans un dictionnaire, converti en JSON dans la page.
La page s'ouvre dans n'importe quel navigateur, sans serveur ni connexion internet.

Sécurité :
  * les données sont dans un bloc <script type="application/json"> : elles ne sont jamais exécutées ;
  * Jinja2 échappe < > & ' dans ce JSON : un libellé piégé ne peut pas fermer le bloc ;
  * le JavaScript écrit les textes avec textContent (jamais innerHTML) ;
  * la page interdit tout chargement extérieur (Content-Security-Policy).
"""
from __future__ import annotations

import datetime as dt
import math
import webbrowser
from pathlib import Path

import numpy as np
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup

DOSSIER_MODELES = Path(__file__).resolve().parent / "modeles"

# Un seul environnement Jinja2 : il garde les modèles compilés en mémoire.
ENVIRONNEMENT = Environment(
    loader=FileSystemLoader(DOSSIER_MODELES),
    autoescape=select_autoescape(["html", "j2"]),   # échappe < > & dans les {{ }}
    undefined=StrictUndefined,                      # variable absente -> erreur, pas un trou silencieux
    keep_trailing_newline=True,
)
# tojson garde l'ordre des clés construit en Python (ordre des couleurs, des colonnes).
ENVIRONNEMENT.policies["json.dumps_kwargs"] = {"sort_keys": False, "ensure_ascii": False}

# Palette de la V2, vérifiée pour le daltonisme. Ordre fixe, jamais recyclée.
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
COULEUR_AUTRES = "#c4c9d2"
SEMAINES_APRES_DIFFUSION = 4     # même valeur que la phase 2 (reference_mises_en_avant.py)
HORIZONS_RUPTURE = (15, 30, 60)  # mêmes horizons que la phase 2 (risque_rupture.py)
# Couleur d'un niveau de risque de rupture (couleurs de la tuile de la V2).
COULEURS_RISQUE = {"probable": "#d9534f", "à surveiller": "#f0a33a", "faible": "#3fb6a8"}


def preparer_pour_json(valeur):
    """Dates en texte « 2025-03-17 », nombres numpy en nombres Python, NaN en null."""
    if isinstance(valeur, dict):
        return {str(cle): preparer_pour_json(element) for cle, element in valeur.items()}
    if isinstance(valeur, (list, tuple)):
        return [preparer_pour_json(element) for element in valeur]
    if isinstance(valeur, dt.datetime):
        return valeur.date().isoformat()
    if isinstance(valeur, dt.date):
        return valeur.isoformat()
    if isinstance(valeur, np.generic):
        valeur = valeur.item()
    if isinstance(valeur, float) and math.isnan(valeur):
        return None
    return valeur


def script_de_la_page(nom_du_script: str) -> Markup:
    """Les outils communs puis le script de la page, lus dans modeles/.

    Ces fichiers font partie du projet (ce ne sont pas des données) : on les insère tels quels.
    """
    texte = ((DOSSIER_MODELES / "outils_pages.js").read_text(encoding="utf-8") + "\n"
             + (DOSSIER_MODELES / nom_du_script).read_text(encoding="utf-8"))
    if "</script" in texte.lower():
        raise ValueError(f"{nom_du_script} ne doit pas contenir « </script »")
    return Markup(texte)


def ecrire_page(nom_du_modele: str, nom_du_script: str, donnees: dict, nom_pharmacie: str, chemin: Path) -> Path:
    html = ENVIRONNEMENT.get_template(nom_du_modele).render(
        donnees=preparer_pour_json(donnees), pharmacie=nom_pharmacie, script=script_de_la_page(nom_du_script))
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(html, encoding="utf-8")
    return chemin


# ---------------------------------------------------------------------------------- les 3 pages
def page_moyenne_ventes_produit(fiche: dict, nom_pharmacie: str, chemin: Path) -> Path:
    """Page 1. fiche = calculs.fiche_produit(...)."""
    donnees = {"fiche": fiche, "semaines_apres": SEMAINES_APRES_DIFFUSION}
    return ecrire_page("moyenne_ventes_produit.html.j2", "moyenne_ventes_produit.js", donnees, nom_pharmacie, chemin)


def page_ventes_tg(fiche: dict, nombre_semaines: int, nom_pharmacie: str, chemin: Path) -> Path:
    """Page 2. fiche = calculs.fiche_emplacement(...)."""
    # Couleur de chaque produit : son rang dans le tableau par produit (le plus vendu d'abord).
    couleurs = {ligne["code_produit"]: PALETTE[rang] if rang < len(PALETTE) else COULEUR_AUTRES
                for rang, ligne in enumerate(fiche["par_produit"])}
    donnees = {"fiche": fiche, "nombre_semaines": nombre_semaines, "couleurs": couleurs, "couleur_autres": COULEUR_AUTRES}
    return ecrire_page("ventes_tg.html.j2", "ventes_tg.js", donnees, nom_pharmacie, chemin)


def page_ventes_tg_globales(performances: list[dict], periode_par_defaut: int, nom_pharmacie: str,
                            chemin: Path) -> Path:
    """Page 3. performances = [{"libelle", "nombre_semaines", "performance": calculs.performance_parc(...)}].

    Toutes les périodes sont dans la page : le sélecteur bascule sans recalcul.
    La couleur d'un emplacement vient de son rang sur la période par défaut et ne change plus ensuite
    (la couleur suit l'emplacement, pas son classement).
    """
    reference = next((periode for periode in performances if periode["nombre_semaines"] == periode_par_defaut),
                     performances[0])
    premiers = [ligne["code_emplacement"] for ligne in reference["performance"]["par_emplacement"][:len(PALETTE)]]
    donnees = {
        "periodes": [{**periode, "par_defaut": periode is reference} for periode in performances],
        "couleurs": dict(zip(premiers, PALETTE)),
        "couleur_autres": COULEUR_AUTRES,
        "ordre_des_series": premiers + ["AUTRES"],
    }
    return ecrire_page("ventes_tg_globales.html.j2", "ventes_tg_globales.js", donnees, nom_pharmacie, chemin)


def page_risques_rupture(risques: dict, nombre_lignes_tuile: int, nom_pharmacie: str, chemin: Path) -> Path:
    """Page 4. risques = calculs.risques_rupture_de_la_pharmacie(...).

    Tous les produits sont dans la page : les choix d'horizon et de niveau se font sans recalcul.
    """
    donnees = {"risques": risques, "horizons": list(HORIZONS_RUPTURE), "couleurs_risque": COULEURS_RISQUE,
               "nombre_lignes_tuile": nombre_lignes_tuile}
    return ecrire_page("risques_rupture.html.j2", "risques_rupture.js", donnees, nom_pharmacie, chemin)


def page_prevision_ventes(prevision: dict, nom_pharmacie: str, chemin: Path) -> Path:
    """Page 5. prevision = calculs.prevision_des_ventes(...) (avec « disponible » à True)."""
    donnees = {"prevision": prevision, "methode_modele": "modèle"}
    return ecrire_page("prevision_ventes.html.j2", "prevision_ventes.js", donnees, nom_pharmacie, chemin)


def ouvrir(chemin: Path) -> None:
    """Ouvre la page dans le navigateur par défaut."""
    adresse = Path(chemin).resolve().as_uri()
    if not webbrowser.open(adresse):
        print(f"Navigateur introuvable : ouvrez {adresse}")
