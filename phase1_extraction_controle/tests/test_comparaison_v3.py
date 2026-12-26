"""La v4 (DuckDB et Polars) doit donner exactement les mêmes résultats que la v3 (pandas).

La v3 est gardée dans tests/version_v3 : c'est la seule partie du projet qui a encore besoin de pandas.
Les deux versions contrôlent les mêmes jeux :
  * le jeu propre et le jeu avec erreurs de donnees_essai ;
  * un jeu abîmé au hasard (graine fixe), avec des cas entre plusieurs mois.
"""
from __future__ import annotations

import csv
import random
import shutil
from pathlib import Path

import polars as pl
import pytest

from conftest import DATE_EXTRACTION, lire_csv_en_texte, lire_propre, sans_message
from controle.orchestration import executer_phase1 as executer_v4
from controle.rapport import EXPLICATION_DES_REGLES
from controle.schemas import TABLES
from version_v3.orchestration import executer_phase1 as executer_v3

NOMBRE_VALEURS_ABIMEES_PAR_FICHIER = 12
# Valeurs mises au hasard à la place des vraies valeurs.
VALEURS_ETRANGES = ["", " ", "deux", "-3", "0", "0,00", "12.5", "-4,20", "2025-02-30", "2031-01-01", "2025-06-15",
                    "25:00", "ph0001", "INCONNU", "a;b", 'guillemet " seul', "l'apostrophe", "\u00a0insécable\u00a0"]


def lire_lignes(chemin: Path) -> list[list[str]]:
    with open(chemin, encoding="utf-8", newline="") as lecture:
        return list(csv.reader(lecture, delimiter=";"))


def ecrire_lignes(chemin: Path, lignes: list[list[str]]) -> None:
    with open(chemin, "w", encoding="utf-8", newline="") as ecriture:
        csv.writer(ecriture, delimiter=";", lineterminator="\n").writerows(lignes)


def abimer_au_hasard(chemin: Path, hasard: random.Random) -> None:
    """Change des valeurs, ajoute des espaces, change la casse, copie et recopie des lignes."""
    lignes = lire_lignes(chemin)
    for _ in range(NOMBRE_VALEURS_ABIMEES_PAR_FICHIER):
        ligne = hasard.choice(lignes[1:])
        position = hasard.randrange(len(ligne))
        valeur = ligne[position]
        ligne[position] = hasard.choice([hasard.choice(VALEURS_ETRANGES), f"  {valeur} ", valeur.lower(),
                                         valeur.upper(), valeur.replace(",", "."), valeur.replace(" ", "  ")])
    for _ in range(3):
        lignes.insert(hasard.randrange(1, len(lignes)), list(hasard.choice(lignes[1:])))     # ligne identique
        presque_identique = list(hasard.choice(lignes[1:]))
        presque_identique[-1] = f" {presque_identique[-1]}"
        lignes.append(presque_identique)
    ecrire_lignes(chemin, lignes)


def ajouter_cas_entre_plusieurs_mois(dossier: Path) -> None:
    """Copie des lignes de janvier dans les fichiers de mars, avec une date de mars."""
    for nom_fichier, colonne_date in [("ventes/tickets", "date_vente"), ("ventes/lignes_tickets", "date_vente"),
                                      ("achats/commandes", "date_commande"),
                                      ("achats/lignes_commande", "date_commande"),
                                      ("achats/lignes_reception", "date_reception")]:
        lignes_janvier = lire_lignes(dossier / f"{nom_fichier}_2025-01.csv")
        chemin_mars = dossier / f"{nom_fichier}_2025-03.csv"
        lignes_mars = lire_lignes(chemin_mars)
        position_date = lignes_janvier[0].index(colonne_date)
        for ligne in lignes_janvier[1:40]:
            copie = list(ligne)
            copie[position_date] = "2025-03-10"
            lignes_mars.append(copie)
        ecrire_lignes(chemin_mars, lignes_mars)
        if nom_fichier == "ventes/lignes_tickets":
            lignes_mars[1][position_date] = "2025-02-10"                          # date hors du mois du fichier
            lignes_mars[2][lignes_mars[0].index("quantite")] = "0"                # quantité nulle
            ecrire_lignes(chemin_mars, lignes_mars)
    # Réceptions de mars plus grandes que leur commande, passée en février.
    chemin_mars = dossier / "achats" / "lignes_reception_2025-03.csv"
    lignes_mars = lire_lignes(chemin_mars)
    codes_fevrier = {ligne[0] for ligne in lire_lignes(dossier / "achats" / "commandes_2025-02.csv")[1:]}
    position_quantite = lignes_mars[0].index("quantite_recue")
    livrees_le_mois_suivant = [ligne for ligne in lignes_mars[1:] if ligne[0] in codes_fevrier]
    assert len(livrees_le_mois_suivant) >= 5
    for ligne in livrees_le_mois_suivant[:5]:
        ligne[position_quantite] = "99999"
    ecrire_lignes(chemin_mars, lignes_mars)


def changer_les_colonnes(chemin: Path) -> None:
    """Colonnes dans un autre ordre, avec une colonne en plus."""
    # Sans remplacer les cases vides : elles doivent rester vides dans le fichier.
    contenu = pl.read_csv(chemin, separator=";", infer_schema=False)
    contenu = contenu.select(reversed(contenu.columns)).with_columns(pl.lit("à ignorer").alias("colonne_en_plus"))
    contenu.write_csv(chemin, separator=";")


@pytest.fixture(scope="session")
def jeu_abime(jeu_avec_erreurs, tmp_path_factory) -> Path:
    copie = tmp_path_factory.mktemp("jeu_abime") / "source d'essai"      # apostrophe et espace dans le chemin
    shutil.copytree(jeu_avec_erreurs, copie)
    ajouter_cas_entre_plusieurs_mois(copie)
    hasard = random.Random(2026)
    for table in TABLES:
        for chemin in sorted(copie.glob(table.motif_fichiers)):
            if len(lire_lignes(chemin)) > 1:
                abimer_au_hasard(chemin, hasard)
    changer_les_colonnes(copie / "ventes" / "lignes_tickets_2025-05.csv")
    changer_les_colonnes(copie / "referentiels" / "produits.csv")
    return copie


def verifier_memes_resultats(dossier_v3: Path, dossier_v4: Path) -> None:
    """Mêmes lignes propres, dans le même ordre, et mêmes fichiers de suivi à l'octet près."""
    for table in TABLES:
        propres_v3 = lire_csv_en_texte(dossier_v3 / "propre" / f"{table.nom}.csv")
        propres_v4 = lire_propre(dossier_v4, table.nom)
        assert propres_v3.columns == propres_v4.columns, table.nom
        assert propres_v3.rows() == propres_v4.rows(), table.nom

    def autres_fichiers(dossier: Path) -> set[str]:
        return {fichier.relative_to(dossier).as_posix() for fichier in dossier.rglob("*")
                if fichier.is_file() and "propre" not in fichier.relative_to(dossier).parts
                and fichier.name != "manifeste.json"}

    assert autres_fichiers(dossier_v3) == autres_fichiers(dossier_v4)
    for nom_fichier in sorted(autres_fichiers(dossier_v3)):
        # Les fins de ligne dépendent du système : elles ne comptent pas.
        texte_v3 = (dossier_v3 / nom_fichier).read_text(encoding="utf-8")
        assert texte_v3 == (dossier_v4 / nom_fichier).read_text(encoding="utf-8"), nom_fichier


def test_jeu_propre_identique(jeu_propre, controle_propre, tmp_path):
    executer_v3(jeu_propre, tmp_path, DATE_EXTRACTION, afficher=sans_message)
    verifier_memes_resultats(tmp_path, controle_propre)


def test_jeu_avec_erreurs_identique(jeu_avec_erreurs, controle_erreurs, tmp_path):
    executer_v3(jeu_avec_erreurs, tmp_path, DATE_EXTRACTION, afficher=sans_message)
    verifier_memes_resultats(tmp_path, controle_erreurs)


def test_jeu_abime_identique(jeu_abime, tmp_path):
    sortie_v3, sortie_v4 = tmp_path / "v3", tmp_path / "v4"
    sortie_v3.mkdir()
    executer_v3(jeu_abime, sortie_v3, DATE_EXTRACTION, afficher=sans_message)
    executer_v4(jeu_abime, sortie_v4, DATE_EXTRACTION, afficher=sans_message)
    verifier_memes_resultats(sortie_v3, sortie_v4)
    # Le jeu abîmé doit déclencher toutes les règles, sinon la comparaison prouve peu de choses.
    regles_vues = set(lire_csv_en_texte(sortie_v4 / "resume_par_regle.csv")["regle"])
    assert set(EXPLICATION_DES_REGLES) == regles_vues
