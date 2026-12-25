#!/usr/bin/env python3
"""Phase 2 : transformation en schéma en étoile et tables d'analyse.

Lit les tables propres de la phase 1 et produit :
  etoile/   : dimensions (dim_) et faits (fait_), en Parquet ;
  analyses/ : tables d'analyse (analyse_), en Parquet et en CSV ;
  dictionnaire_des_donnees.csv : chaque table et chaque colonne.

Exemples :
    python phase2_transformation/transformer.py --controle data/controle --sortie data/entrepot
    python phase2_transformation/transformer.py --controle data/controle --sortie data/entrepot --remplacer
    python phase2_transformation/transformer.py --controle data/controle --sortie data/entrepot --memoire-max-go 4 --processus 2

Sécurité :
  * les fichiers de la phase 1 sont lus, jamais modifiés ;
  * pendant les requêtes SQL, DuckDB n'a accès qu'au dossier propre/ de la phase 1 ;
  * écriture uniquement dans --sortie ; un dossier rempli n'est vidé qu'avec --remplacer
    et s'il contient le fichier témoin de ce script.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from transformation.execution import executer_phase2  # noqa: E402

FICHIER_TEMOIN = "RESULTAT_PHASE2.txt"
SOUS_DOSSIERS_PRODUITS = ("etoile", "analyses")
FICHIERS_PRODUITS = ("dictionnaire_des_donnees.csv", "manifeste.json", "evaluation_effet_mises_en_avant.csv")


def verifier_dossiers(controle: Path, sortie: Path, remplacer: bool) -> None:
    controle, sortie = controle.resolve(), sortie.resolve()
    if not (controle / "propre").is_dir():
        raise SystemExit(f"Refus : {controle} ne contient pas de dossier propre/ (lance d'abord la phase 1).")
    if sortie == controle or controle in sortie.parents or sortie in controle.parents:
        raise SystemExit("Refus : le dossier de sortie ne doit pas être dans le dossier de la phase 1, ni le contenir.")
    if sortie == Path(sortie.anchor) or sortie == Path.home().resolve():
        raise SystemExit("Refus : choisis un sous-dossier dédié, pas la racine ni le dossier personnel.")
    if sortie.exists():
        if not sortie.is_dir():
            raise SystemExit(f"Refus : {sortie} existe et n'est pas un dossier.")
        if any(sortie.iterdir()):
            if not remplacer:
                raise SystemExit(f"Refus : {sortie} n'est pas vide. Ajoute --remplacer pour refaire la transformation.")
            if not (sortie / FICHIER_TEMOIN).is_file():
                raise SystemExit(f"Refus : {sortie} ne vient pas de ce script ({FICHIER_TEMOIN} absent).")
            for nom in SOUS_DOSSIERS_PRODUITS:
                sous_dossier = sortie / nom
                if sous_dossier.is_dir() and not sous_dossier.is_symlink():
                    shutil.rmtree(sous_dossier)
            for nom in FICHIERS_PRODUITS:
                (sortie / nom).unlink(missing_ok=True)
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / FICHIER_TEMOIN).write_text("Résultat de phase2_transformation.\n", encoding="utf-8")


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lecteur.add_argument("--controle", type=Path, required=True, help="dossier de sortie de la phase 1")
    lecteur.add_argument("--sortie", type=Path, required=True, help="dossier des tables produites")
    lecteur.add_argument("--remplacer", action="store_true", help="refaire la transformation dans un dossier existant")
    lecteur.add_argument("--memoire-max-go", type=int, default=None,
                         help="mémoire maximale de DuckDB, en Go (défaut : la moitié de l'ordinateur)")
    lecteur.add_argument("--processus", type=int, default=None,
                         help="pharmacies analysées en même temps (défaut : une par cœur)")
    options = lecteur.parse_args(arguments)
    if options.memoire_max_go is not None and options.memoire_max_go < 1:
        raise SystemExit("Refus : --memoire-max-go doit être au moins 1.")
    if options.processus is not None and options.processus < 1:
        raise SystemExit("Refus : --processus doit être au moins 1.")
    verifier_dossiers(options.controle, options.sortie, options.remplacer)
    print(f"Transformation de {options.controle.resolve()}")
    manifeste = executer_phase2(options.controle, options.sortie, memoire_max_go=options.memoire_max_go,
                                 nombre_processus=options.processus)
    print(f"Terminé en {manifeste['duree_secondes']} s : {len(manifeste['tables'])} tables dans {options.sortie.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
