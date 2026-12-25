# dynproject3 — Outil statistique et prévisionnel pour la parapharmacie

Projet d'étude en data analyse et IA : ventes de parapharmacie, stocks, commandes,
unités gratuites, têtes de gondole et prévision.

## Architecture en 4 phases

Chaque phase ne lit que les sorties de la phase précédente. Chacune a son dossier, son README et ses tests.

| Phase | Dossier | Rôle | État |
|---|---|---|---|
| 1 | `phase1_extraction_controle/` | Extraction et contrôle avec DuckDB, mois par mois : corrections, valeurs manquantes, doublons, règles métier, quarantaine, rapport qualité | ✅ |
| 2 | `phase2_transformation/` | Transformation en SQL : schéma en étoile, analyses (ABC, saisonnalité, effet des têtes de gondole, unités gratuites, stock) | ✅ |
| 3 | `phase3_chargement_affichage/` | Chargement dans une base DuckDB et tableau de bord Streamlit (10 onglets) | ✅ |

Les **analyses de la V2** (fiche produit, fiche emplacement, parc, prévision, risque de rupture, tuile)
sont refaites dans l'architecture V3 : calculs en phase 2, chargement en phase 3, routes `/analyses-v2/...` de l'API,
et 5 onglets du tableau de bord Streamlit (moyenne des ventes produit, ventes TG, ventes TG globales, risque de rupture, prévision).

Une **API** (FastAPI) donne accès aux résultats et lance les phases : voir [api/README.md](api/README.md)
et l'étude [docs/ETUDE_API.md](docs/ETUDE_API.md). Étape 1 (lecture) ✅ ; étape 2 (lancement et suivi des phases) ✅.

Le **tableau de bord Streamlit** affiche tous les résultats (le front HTML de l'API a été supprimé).

## Commandes importantes

Toutes les commandes se lancent **depuis la racine du dépôt**, dans l'environnement virtuel.
Sous Windows (PowerShell), remplacer `/` par `\` dans les chemins si besoin.

### 1. Installer l'environnement (une fois)

```bash
python -m venv .venv
source .venv/bin/activate                    # Windows : .venv\Scripts\activate
pip install -r requirements.txt              # dépendances de tout le projet
```

### 2. Lancer la chaîne de données

Les données brutes sont dans `data/brut` (ou `data/brut_erreurs` pour un jeu avec erreurs à corriger).

Le plus simple : `lancer_chaine.py` enchaîne les phases et s'arrête à la première erreur.
Arrêter le tableau de bord avant (sous Windows, une base ouverte ne peut pas être remplacée).

```bash
python lancer_chaine.py                # phases 1 -> 2 -> 3 : nouvelles lignes dans data/brut
python lancer_chaine.py --depuis 2     # phases 2 -> 3      : code de la phase 2 modifié, données inchangées
python lancer_chaine.py --depuis 3     # phase 3 seule      : code du chargement modifié
```

Seule la phase 1 lit `data/brut` : de nouvelles lignes demandent toujours de repartir de la phase 1.
Le tableau de bord et l'API lisent seulement la base : sans la phase 3, rien ne change à l'écran.

Les mêmes phases, une par une :

```bash
# Phase 1 : extraction et contrôle (data/brut -> data/controle) ; --memoire-max-go 8 pour limiter la mémoire
python phase1_extraction_controle/extraire_et_controler.py --source data/brut --sortie data/controle --remplacer

# Phase 2 : transformation (data/controle -> data/entrepot), 10 à 20 s par pharmacie sur 4 cœurs ;
# --memoire-max-go 8 pour limiter la mémoire, --processus 2 pour utiliser moins de cœurs
python phase2_transformation/transformer.py --controle data/controle --sortie data/entrepot --remplacer

# Phase 3 : chargement de la base (data/entrepot -> data/dynproject3.duckdb), 8 s pour 21 pharmacies
python phase3_chargement_affichage/charger.py --entrepot data/entrepot --controle data/controle --base data/dynproject3.duckdb --remplacer
```

Contrôles de qualité (sur un jeu avec erreurs injectées et sa vérité terrain) :

```bash
python phase1_extraction_controle/evaluer_controles.py --source data/brut_erreurs --controle data/controle
python phase2_transformation/evaluer_effet_mises_en_avant.py --source data/brut_erreurs --entrepot data/entrepot
```

### 2 bis. Mesurer les performances de la chaîne

`mesurer_chaine.py` lance les phases une par une et note, pour chacune, la durée et la mémoire maximum.
Les résultats s'ajoutent à `mesures/mesures.csv` : une ligne par phase, avec la machine, le nombre de pharmacies
et une étiquette pour la version mesurée. Les jeux de 100 ou 300 pharmacies se font avec le générateur `phase-0`
(option `--processus` pour aller plus vite).

```bash
python mesurer_chaine.py --donnees data --etiquette v3-depart               # phases 1 -> 2 -> 3
python mesurer_chaine.py --donnees data_100 --etiquette v3-depart           # autre jeu : data_100/brut
python mesurer_chaine.py --donnees data --etiquette v3-depart --depuis 2    # phases 2 -> 3 seulement
```

Chaque phase tourne dans un processus Python à part, ce qui permet de mesurer sa mémoire seule.
Aucune commande système n'est lancée.

### 3. Tableau de bord Streamlit

```bash
streamlit run phase3_chargement_affichage/tableau_de_bord.py --server.address 127.0.0.1 --client.toolbarMode viewer
```

Ouvrir **http://127.0.0.1:8501** (lecture seule, ouvert seulement sur l'ordinateur local). Arrêt : `Ctrl+C`.
Onglets : vue d'ensemble, produits, moyenne des ventes produit, têtes de gondole, ventes TG, ventes TG globales,
achats et stock, risque de rupture, prévision des ventes, qualité des données.

### 3 bis. Pages HTML reprises de la V2

Après le chargement, chaque script écrit une page HTML autonome dans `data/pages_html/`
(s'ouvre dans le navigateur, sans serveur). `--ouvrir` l'ouvre tout de suite.

```bash
# 1. Moyenne des ventes d'un produit (défaut : le produit le plus mis en avant)
python phase3_chargement_affichage/scripts/page_moyenne_ventes_produit.py --pharmacie PH0001 --ouvrir
python phase3_chargement_affichage/scripts/page_moyenne_ventes_produit.py --pharmacie PH0001 --liste
python phase3_chargement_affichage/scripts/page_moyenne_ventes_produit.py --pharmacie PH0001 --produit PARA0060 --semaines 104

# 2. Ventes d'une tête de gondole ou d'une vitrine
python phase3_chargement_affichage/scripts/page_ventes_tg.py --pharmacie PH0001 --liste
python phase3_chargement_affichage/scripts/page_ventes_tg.py --pharmacie PH0001 --emplacement PH0001-TG04 --ouvrir
python phase3_chargement_affichage/scripts/page_ventes_tg.py --pharmacie PH0001 --tous

# 3. Ventes de toutes les têtes de gondole (3, 6, 12 et 24 derniers mois dans la même page)
python phase3_chargement_affichage/scripts/page_ventes_tg_globales.py --pharmacie PH0001 --ouvrir
python phase3_chargement_affichage/scripts/page_ventes_tg_globales.py --toutes

# 4. Risque de rupture à 15, 30 et 60 jours (calculé en phase 2) : compteurs, tuile, tableau
python phase3_chargement_affichage/scripts/page_risques_rupture.py --pharmacie PH0001 --ouvrir
python phase3_chargement_affichage/scripts/page_risques_rupture.py --pharmacie PH0001 --tuile 8 --csv

# 5. Prévision des ventes des 4 semaines à venir (calculée en phase 2, il faut au moins 86 semaines de données)
python phase3_chargement_affichage/scripts/page_prevision_ventes.py --pharmacie PH0001 --ouvrir
python phase3_chargement_affichage/scripts/page_prevision_ventes.py --toutes --csv
```

### 4. API

En local, sans clé :

```bash
python -m api.lancer_api --sans-cle                  # port 8000 par défaut
python -m api.lancer_api --sans-cle --port 8001      # autre port
```

Avec des clés (voir [api/README.md](api/README.md)) :

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"          # générer une clé
export DYNPROJECT_API_CLES="thierry:execution:<clé n°1>,front:lecture:<clé n°2>"
# Windows (PowerShell) : $env:DYNPROJECT_API_CLES = "thierry:execution:<clé n°1>,front:lecture:<clé n°2>"
python -m api.lancer_api
```

| Adresse | Contenu |
|---|---|
| http://127.0.0.1:8000/docs | documentation interactive de l'API (Swagger) |
| http://127.0.0.1:8000/api/v1/sante | état de l'API (sans clé) |
| http://127.0.0.1:8000/api/v1/etat | état des phases (dossiers présents ou non) |

Lancer une phase par l'API (clé `execution`) :

```bash
curl -X POST http://127.0.0.1:8000/api/v1/phases/1/executions -H "X-API-Key: <clé>" -H "Content-Type: application/json" -d "{}"   # phases 1, 2 ou 3
curl http://127.0.0.1:8000/api/v1/executions -H "X-API-Key: <clé>"      # suivre les exécutions
```

### 5. Tests

Chaque partie a son propre `conftest.py`. On peut tout lancer depuis la racine, ou partie par partie.
Les fichiers de test ont des noms uniques (ex. `test_securite_phase1.py`) : pytest refuse deux fichiers de même nom.

```bash
python -m pytest                                     # tous les tests Python depuis la racine
python -m pytest donnees_essai
python -m pytest phase1_extraction_controle
python -m pytest phase2_transformation
python -m pytest phase3_chargement_affichage
python -m pytest tests_chaine                           # lancer_chaine.py
python -m pytest api
```

### 6. Avec Docker

```bash
docker compose run --rm phase1                       # data/brut -> data/controle
docker compose run --rm phase2                       # data/controle -> data/entrepot
docker compose run --rm phase3 python charger.py --entrepot /app/data/entrepot --controle /app/data/controle --base /app/data/dynproject3.duckdb --remplacer
docker compose up tableau_de_bord                    # http://127.0.0.1:8501
docker compose up api                                # http://127.0.0.1:8000/docs (clés : variable DYNPROJECT_API_CLES)
```

### 7. Git

```bash
git checkout -b ma-branche                           # travailler sur une branche
git pull origin main                                 # récupérer main
git push origin --delete nom-de-branche              # supprimer une branche sur GitHub
```

Le dossier `data/` est ignoré par git.
