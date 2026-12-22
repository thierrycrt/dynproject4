"""Mesure la durée et la mémoire de chaque phase de la chaîne, et les note dans un fichier CSV.

Sert à comparer les versions (V3 de départ, puis V4) et les tailles de jeux (21, 100, 300 pharmacies).

Usage, depuis la racine du projet (Linux ou Windows) :
    python mesurer_chaine.py --donnees data --etiquette v3-depart
    python mesurer_chaine.py --donnees data_300 --etiquette v3-depart --depuis 2

Le dossier --donnees doit contenir brut/ (fait par le générateur phase-0).
Chaque mesure ajoute une ligne par phase dans mesures/mesures.csv (ou le fichier --resultats).

Comment on mesure :
  * chaque phase tourne dans un processus Python à part, lancé par le module standard multiprocessing ;
  * on relève la mémoire de ce processus toutes les 0,2 s et on garde le maximum ;
  * aucune commande système n'est lancée : la phase est appelée directement, comme dans lancer_chaine.py.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import multiprocessing
import os
import platform
import sys
import time
from pathlib import Path

import psutil

DOSSIER_PROJET = Path(__file__).resolve().parent
if str(DOSSIER_PROJET) not in sys.path:
    sys.path.insert(0, str(DOSSIER_PROJET))

import lancer_chaine  # noqa: E402

# Intervalle entre deux relevés de mémoire, en secondes.
INTERVALLE_RELEVE_SECONDES = 0.2
OCTETS_PAR_MO = 1024 * 1024
OCTETS_PAR_GO = 1024 * 1024 * 1024

COLONNES_RESULTATS = [
    "date_mesure", "etiquette", "systeme", "nombre_coeurs", "ram_totale_go",
    "dossier_donnees", "nombre_pharmacies", "taille_brut_go",
    "numero_phase", "nom_phase", "duree_secondes", "ram_maximum_mo", "reussite",
]


def lancer_phase_dans_ce_processus(numero_phase: int, options: list[str]) -> None:
    """Exécuté dans le processus à part : lance la phase et sort avec 0 (réussite) ou 1 (échec)."""
    reussite = lancer_chaine.lancer_phase(numero_phase, options)
    sys.exit(0 if reussite else 1)


def memoire_du_processus(processus: psutil.Process) -> int:
    """Mémoire utilisée par le processus et ses éventuels processus enfants, en octets."""
    total = 0
    for morceau in [processus, *processus.children(recursive=True)]:
        try:
            total += morceau.memory_info().rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass  # le processus vient de se terminer
    return total


def mesurer_une_phase(numero_phase: int, options: list[str]) -> dict:
    """Lance une phase dans un processus à part et renvoie sa durée, sa mémoire maximum et sa réussite."""
    # Mode « spawn » : un Python neuf pour chaque phase, comme sous Windows, sur tous les systèmes.
    processus_phase = multiprocessing.get_context("spawn").Process(target=lancer_phase_dans_ce_processus,
                                                                    args=(numero_phase, options))
    heure_depart = time.perf_counter()
    processus_phase.start()
    suivi = psutil.Process(processus_phase.pid)
    memoire_maximum = 0
    while processus_phase.is_alive():
        try:
            memoire_maximum = max(memoire_maximum, memoire_du_processus(suivi))
        except psutil.NoSuchProcess:
            break
        processus_phase.join(INTERVALLE_RELEVE_SECONDES)
    processus_phase.join()
    return {
        "duree_secondes": round(time.perf_counter() - heure_depart, 1),
        "ram_maximum_mo": round(memoire_maximum / OCTETS_PAR_MO),
        "reussite": processus_phase.exitcode == 0,
    }


def compter_pharmacies(dossier_brut: Path) -> int | None:
    """Nombre de pharmacies différentes du jeu brut. None si le référentiel manque.

    Un jeu avec erreurs peut contenir une pharmacie en double (« ph0001 » et « PH0001 ») :
    on compte les codes sans tenir compte des majuscules ni des espaces.
    """
    fichier = dossier_brut / "referentiels" / "pharmacies.csv"
    if not fichier.is_file():
        return None
    with open(fichier, encoding="utf-8", newline="") as lecture:
        codes = {ligne.get("code_pharmacie", "").strip().upper() for ligne in csv.DictReader(lecture, delimiter=";")}
    codes.discard("")
    return len(codes)


def taille_du_dossier(dossier: Path) -> int:
    """Taille totale des fichiers du dossier, en octets (les liens ne sont pas suivis)."""
    return sum(fichier.stat().st_size for fichier in dossier.rglob("*")
               if fichier.is_file() and not fichier.is_symlink())


def ecrire_resultats(fichier_resultats: Path, lignes: list[dict]) -> None:
    """Ajoute les lignes à la fin du fichier CSV (l'en-tête est écrit à la création du fichier)."""
    fichier_resultats.parent.mkdir(parents=True, exist_ok=True)
    nouveau_fichier = not fichier_resultats.exists()
    with open(fichier_resultats, "a", encoding="utf-8", newline="") as ecriture:
        redacteur = csv.DictWriter(ecriture, fieldnames=COLONNES_RESULTATS, delimiter=";")
        if nouveau_fichier:
            redacteur.writeheader()
        redacteur.writerows(lignes)


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lecteur.add_argument("--donnees", type=Path, default=DOSSIER_PROJET / "data",
                         help="dossier des données, qui contient brut/ (défaut : data/)")
    lecteur.add_argument("--etiquette", required=True,
                         help="nom de la version mesurée, par exemple v3-depart ou v4-phase1-duckdb")
    lecteur.add_argument("--depuis", type=int, choices=[1, 2, 3], default=1, help="première phase mesurée (défaut : 1)")
    lecteur.add_argument("--resultats", type=Path, default=DOSSIER_PROJET / "mesures" / "mesures.csv",
                         help="fichier CSV des résultats (défaut : mesures/mesures.csv)")
    lecteur.add_argument("--date-extraction", type=dt.date.fromisoformat, default=dt.date.today(),
                         help="phase 1 : AAAA-MM-JJ (défaut : aujourd'hui)")
    options = lecteur.parse_args(arguments)

    # Vérifications avant de lancer quoi que ce soit.
    dossier_donnees = options.donnees.resolve()
    if not (dossier_donnees / "brut").is_dir():
        print(f"Refus : {dossier_donnees / 'brut'} n'existe pas.")
        return 1
    if options.resultats.suffix.lower() != ".csv":
        print("Refus : le fichier de résultats doit finir par .csv")
        return 1
    if not options.etiquette.replace("-", "").replace("_", "").replace(".", "").isalnum():
        print("Refus : l'étiquette ne doit contenir que des lettres, des chiffres, « - », « _ » et « . »")
        return 1

    # Ce qui ne change pas d'une phase à l'autre : la machine et le jeu de données.
    description_commune = {
        "date_mesure": dt.datetime.now().isoformat(timespec="seconds"),
        "etiquette": options.etiquette,
        "systeme": f"{platform.system()} {platform.release()}",
        "nombre_coeurs": os.cpu_count(),
        "ram_totale_go": round(psutil.virtual_memory().total / OCTETS_PAR_GO, 1),
        "dossier_donnees": dossier_donnees.name,
        "nombre_pharmacies": compter_pharmacies(dossier_donnees / "brut"),
        "taille_brut_go": round(taille_du_dossier(dossier_donnees / "brut") / OCTETS_PAR_GO, 2),
    }
    print(f"Mesure « {options.etiquette} » sur {description_commune['nombre_pharmacies']} pharmacies "
          f"({description_commune['taille_brut_go']} Go de données brutes)")

    options_par_phase = lancer_chaine.options_des_phases(dossier_donnees, options.date_extraction)
    lignes_resultats = []
    code_retour = 0
    for numero_phase in (1, 2, 3):
        if numero_phase < options.depuis:
            continue
        mesure = mesurer_une_phase(numero_phase, options_par_phase[numero_phase])
        lignes_resultats.append({**description_commune, "numero_phase": numero_phase,
                                 "nom_phase": lancer_chaine.NOMS_DES_PHASES[numero_phase], **mesure})
        print(f"--> Phase {numero_phase} : {mesure['duree_secondes']} s, {mesure['ram_maximum_mo']} Mo au maximum")
        if not mesure["reussite"]:
            print(f"Échec de la phase {numero_phase} : les phases suivantes ne sont pas mesurées.")
            code_retour = 1
            break

    ecrire_resultats(options.resultats, lignes_resultats)
    print(f"Résultats ajoutés dans {options.resultats}")
    return code_retour


if __name__ == "__main__":
    sys.exit(main())
