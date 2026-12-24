#!/usr/bin/env python3
"""Phase 1 : extraction et contrôle des données brutes.

Lit les fichiers de la phase 0 sans les modifier, corrige ce qui peut l'être,
isole les retours clients et met en quarantaine les lignes fausses.
Les gros fichiers sont traités mois par mois avec DuckDB : la mémoire utilisée reste limitée.

Exemples :
    python phase1_extraction_controle/extraire_et_controler.py --source data/brut --sortie data/controle
    python phase1_extraction_controle/extraire_et_controler.py --source data/brut --sortie data/controle --remplacer

Sécurité :
  * les fichiers source sont lus, jamais modifiés (vérifié par empreinte SHA-256) ;
  * DuckDB ne peut lire et écrire que dans --source et --sortie (réglage verrouillé) ;
  * pas d'accès réseau, pas de commande système ;
  * écriture uniquement dans --sortie, qui ne peut pas être dans --source ni le contenir ;
  * un dossier déjà rempli n'est vidé qu'avec --remplacer et s'il contient le fichier témoin de ce script.
"""
from __future__ import annotations

import argparse
import datetime as dt
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from controle.orchestration import SOUS_DOSSIERS_SORTIE, executer_phase1  # noqa: E402

FICHIER_TEMOIN = "RESULTAT_PHASE1.txt"
FICHIERS_PRODUITS = ("corrections.csv", "resume_par_table.csv", "resume_par_regle.csv", "rapport_qualite.html",
                     "manifeste.json", "evaluation_verite_terrain.csv")


def verifier_dossiers(source: Path, sortie: Path, remplacer: bool) -> None:
    """Refuse toute configuration risquée avant d'écrire quoi que ce soit."""
    source, sortie = source.resolve(), sortie.resolve()
    if not source.is_dir():
        raise SystemExit(f"Refus : le dossier source {source} n'existe pas.")
    if not (source / "referentiels").is_dir():
        raise SystemExit(f"Refus : {source} ne ressemble pas à un jeu de la phase 0 (dossier referentiels absent).")
    if sortie == source or source in sortie.parents or sortie in source.parents:
        raise SystemExit("Refus : le dossier de sortie ne doit pas être dans le dossier source, ni le contenir.")
    if sortie == Path(sortie.anchor) or sortie == Path.home().resolve():
        raise SystemExit("Refus : choisis un sous-dossier dédié, pas la racine ni le dossier personnel.")
    if sortie.exists():
        if not sortie.is_dir():
            raise SystemExit(f"Refus : {sortie} existe et n'est pas un dossier.")
        if any(sortie.iterdir()):
            if not remplacer:
                raise SystemExit(f"Refus : {sortie} n'est pas vide. Ajoute --remplacer pour refaire le contrôle.")
            if not (sortie / FICHIER_TEMOIN).is_file():
                raise SystemExit(f"Refus : {sortie} ne vient pas de ce script ({FICHIER_TEMOIN} absent).")
            # On ne supprime que ce que le script a créé.
            for nom in SOUS_DOSSIERS_SORTIE:
                sous_dossier = sortie / nom
                if sous_dossier.is_dir() and not sous_dossier.is_symlink():
                    shutil.rmtree(sous_dossier)
            for nom in FICHIERS_PRODUITS:
                (sortie / nom).unlink(missing_ok=True)
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / FICHIER_TEMOIN).write_text("Résultat de phase1_extraction_controle.\n", encoding="utf-8")


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lecteur.add_argument("--source", type=Path, required=True, help="dossier construit par la phase 0")
    lecteur.add_argument("--sortie", type=Path, required=True, help="dossier des résultats")
    lecteur.add_argument("--date-extraction", type=dt.date.fromisoformat, default=dt.date.today(),
                         help="AAAA-MM-JJ ; une date après celle-ci est « dans le futur » (défaut : aujourd'hui)")
    lecteur.add_argument("--remplacer", action="store_true", help="refaire le contrôle dans un dossier existant")
    lecteur.add_argument("--memoire-max-go", type=int, default=None,
                         help="mémoire maximum de DuckDB, en Go (défaut : la moitié de la mémoire de l'ordinateur)")
    options = lecteur.parse_args(arguments)
    if options.memoire_max_go is not None and options.memoire_max_go < 1:
        raise SystemExit("Refus : --memoire-max-go doit être au moins 1.")
    verifier_dossiers(options.source, options.sortie, options.remplacer)
    print(f"Contrôle de {options.source.resolve()}")
    manifeste = executer_phase1(options.source, options.sortie, options.date_extraction,
                                memoire_max_go=options.memoire_max_go)
    print(f"Terminé en {manifeste['duree_secondes']} s : {manifeste['lignes_propres']} lignes propres, "
          f"{manifeste['lignes_rejetees']} en quarantaine, {manifeste['lignes_isolees']} isolées, "
          f"{manifeste['valeurs_corrigees']} valeurs corrigées.")
    print(f"Rapport : {(options.sortie / 'rapport_qualite.html').resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
