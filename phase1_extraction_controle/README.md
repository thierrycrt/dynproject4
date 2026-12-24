# Phase 1 — Extraction et contrôle

Cette phase lit les fichiers bruts de la phase 0 **sans jamais les modifier**.
Elle corrige ce qui peut l'être, isole les retours clients et met en quarantaine les lignes fausses.
Chaque décision est expliquée : rien n'est jeté en silence.

Depuis la v4, les contrôles sont écrits en SQL et exécutés par **DuckDB**, un fichier mensuel à la fois :
la mémoire utilisée reste limitée, même sur un jeu de plusieurs dizaines de Go. Les règles sont celles de la v3.

Pour comprendre comment les contrôles fonctionnent : [FONCTIONNEMENT.md](FONCTIONNEMENT.md).

## Lancer

Depuis la racine du dépôt, après la phase 0 :

```bash
pip install -r phase1_extraction_controle/requirements.txt
python -m pytest phase1_extraction_controle                       # tests (environ 1 min)

python phase1_extraction_controle/extraire_et_controler.py --source data/brut --sortie data/controle
```

Pour mesurer la qualité des contrôles, sur un jeu avec erreurs injectées :

```bash
python phase0_construction_donnees/construire_donnees.py --sortie data/brut_erreurs --erreurs
python phase1_extraction_controle/extraire_et_controler.py --source data/brut_erreurs --sortie data/controle_erreurs
python phase1_extraction_controle/evaluer_controles.py --source data/brut_erreurs --controle data/controle_erreurs
```

Avec Docker : `docker compose run --rm phase1` (lit `data/brut`, écrit `data/controle`).

Options : `--date-extraction AAAA-MM-JJ` (une date après celle-ci est « dans le futur » ; par défaut aujourd'hui),
`--remplacer` (refaire le contrôle dans un dossier existant),
`--memoire-max-go N` (mémoire maximum de DuckDB ; par défaut la moitié de la mémoire de l'ordinateur).

Pendant le contrôle, le dossier `en_cours/` de la sortie contient les fichiers de travail. Il est effacé à la fin.
S'il reste après une coupure, relancer avec `--remplacer`.

## Résultats

| Fichier ou dossier | Contenu |
|---|---|
| `propre/<table>/*.parquet` | lignes valides (corrigées si besoin), un fichier Parquet par fichier source, valeurs en texte : c'est l'entrée de la phase 2 |
| `isoles/<table>.csv` | lignes justes mais à traiter à part (retours clients) |
| `quarantaine/<table>.csv` | lignes rejetées, avec la règle, le détail, le fichier et le numéro de ligne d'origine |
| `corrections.csv` | chaque valeur corrigée : avant, après, règle |
| `rapport_qualite.html` | rapport lisible dans un navigateur |
| `resume_par_table.csv`, `resume_par_regle.csv` | les chiffres du rapport |
| `manifeste.json` | date d'extraction, totaux, empreinte SHA-256 de chaque fichier source |
| `evaluation_verite_terrain.csv` | écrit par `evaluer_controles.py` : score par type d'erreur |

## Mêmes résultats que la v3

`tests/version_v3/` garde une copie de la phase 1 de la v3 (pandas). `tests/test_comparaison_v3.py` lance les deux
versions sur trois jeux (propre, avec erreurs, abîmé au hasard) : mêmes lignes propres, dans le même ordre,
et mêmes fichiers de quarantaine, de corrections et de résumé.

Mesures sur la même machine (4 cœurs, 15 Go de mémoire) :

| Jeu | Lignes lues | v3 (pandas) | v4 (DuckDB) |
|---|---|---|---|
| 21 pharmacies, 24 mois, avec erreurs (0,5 Go) | 8,6 millions | 126 s, 5,9 Go de mémoire | 47 s, 0,6 Go |
| 101 pharmacies, 3 mois (0,4 Go) | 6,5 millions | 98 s, 3,0 Go | 17 s, 0,6 Go (`--memoire-max-go 1`) |
| 101 pharmacies, 24 mois (2,8 Go) | 48,0 millions | non mesuré | 123 s, 1,3 Go |

Place sur le disque pendant le contrôle : environ 20 % de la taille du jeu source, en plus des résultats.

Sur un très petit jeu, la v3 reste plus rapide : la v4 a un coût fixe par fichier.

## Sécurité

* Les fichiers source sont lus en texte et jamais modifiés : leurs empreintes SHA-256 sont comparées avant et après.
* La phase 1 ne lit jamais `_verite_terrain/` : seul `evaluer_controles.py` l'utilise, pour noter le résultat.
* DuckDB ne peut lire et écrire que dans `--source` et `--sortie`. Ce réglage est verrouillé et testé.
* Écriture uniquement dans `--sortie`, qui ne peut être ni dans la source ni la contenir.
  Un dossier rempli n'est vidé qu'avec `--remplacer` et s'il contient `RESULTAT_PHASE1.txt`.
* Le rapport HTML n'a ni script ni lien externe, et tout texte venant des données est échappé.
* Pas d'accès réseau, pas de commande système, pas d'`eval` : vérifié par `tests/test_securite_phase1.py`.

## Organisation du code

| Fichier | Rôle |
|---|---|
| `extraire_et_controler.py` | point d'entrée, vérification des dossiers |
| `evaluer_controles.py` | comparaison avec la vérité terrain de la phase 0 |
| `controle/schemas.py` | description des tables : colonnes, types, clés, références |
| `controle/sql/outils_controle.sql` | outils SQL : espaces, accents, formats attendus, clé EAN, conversion des nombres |
| `controle/regles.py` | règles sur une seule ligne : valeurs, dates, montants, quantités |
| `controle/traitement.py` | lecture, corrections, doublons, références et règles entre tables |
| `controle/base_de_travail.py` | base DuckDB : mémoire, dossiers autorisés, tables de suivi |
| `controle/orchestration.py` | ordre des tables, écriture des résultats |
| `controle/rapport.py` | résumés et rapport HTML |
