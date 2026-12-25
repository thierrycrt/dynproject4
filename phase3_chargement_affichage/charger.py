#!/usr/bin/env python3
"""Phase 3, étape 1 : chargement des tables dans la base DuckDB du tableau de bord.

Exemple :
    python phase3_chargement_affichage/charger.py --entrepot data/entrepot --controle data/controle \\
        --base data/dynproject3.duckdb

Sécurité :
  * les dossiers des phases 1 et 2 sont lus, jamais modifiés ;
  * la base n'est remplacée qu'avec --remplacer, et seulement si c'est un fichier .duckdb ;
  * la nouvelle base est construite à côté, puis mise à sa place une fois complète.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from chargement.chargement import MEMOIRE_PAR_DEFAUT_GO, charger_base  # noqa: E402


def verifier_chemins(entrepot: Path, base: Path, remplacer: bool) -> None:
    entrepot, base = entrepot.resolve(), base.resolve()
    if not (entrepot / "manifeste.json").is_file():
        raise SystemExit(f"Refus : {entrepot} ne vient pas de la phase 2 (manifeste.json absent).")
    if base.suffix != ".duckdb":
        raise SystemExit("Refus : la base doit être un fichier .duckdb.")
    if entrepot in base.parents:
        raise SystemExit("Refus : la base ne doit pas être dans le dossier de la phase 2.")
    if base.exists() and not remplacer:
        raise SystemExit(f"Refus : {base} existe déjà. Ajoute --remplacer pour la reconstruire.")
    if base.exists() and not base.is_file():
        raise SystemExit(f"Refus : {base} n'est pas un fichier.")
    base.parent.mkdir(parents=True, exist_ok=True)


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lecteur.add_argument("--entrepot", type=Path, required=True, help="dossier de sortie de la phase 2")
    lecteur.add_argument("--controle", type=Path, help="dossier de sortie de la phase 1 (pour l'onglet qualité)")
    lecteur.add_argument("--base", type=Path, required=True, help="fichier de base DuckDB à créer (.duckdb)")
    lecteur.add_argument("--remplacer", action="store_true", help="reconstruire une base existante")
    lecteur.add_argument("--memoire-max-go", type=int, default=MEMOIRE_PAR_DEFAUT_GO,
                         help=f"mémoire maximale de DuckDB, en Go (défaut : {MEMOIRE_PAR_DEFAUT_GO})")
    options = lecteur.parse_args(arguments)
    if options.memoire_max_go < 1:
        raise SystemExit("Refus : --memoire-max-go doit être au moins 1.")
    verifier_chemins(options.entrepot, options.base, options.remplacer)
    print(f"Chargement de {options.entrepot.resolve()}")
    resume = charger_base(options.entrepot, options.controle, options.base, memoire_max_go=options.memoire_max_go)
    print(f"Terminé en {resume['duree_secondes']} s : {resume['tables']} tables dans {resume['base']}")
    print("Tableau de bord : streamlit run phase3_chargement_affichage/tableau_de_bord.py --server.address 127.0.0.1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
