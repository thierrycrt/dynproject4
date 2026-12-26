# Phase 3 — Chargement et affichage

Cette phase charge les tables de la phase 2 dans une **base DuckDB**, puis les affiche dans un **tableau de bord**
(Streamlit) que l'on ouvre dans son navigateur.
Pour comprendre comment ça marche : [FONCTIONNEMENT.md](FONCTIONNEMENT.md).

## Lancer

Depuis la racine du dépôt, après les phases 0, 1 et 2 :

```bash
pip install -r phase3_chargement_affichage/requirements.txt
python -m pytest phase3_chargement_affichage                     # tests (environ 20 s)

# 1. Chargement
python phase3_chargement_affichage/charger.py --entrepot data/entrepot --controle data/controle \
    --base data/dynproject3.duckdb

# 2. Tableau de bord : ouvre http://127.0.0.1:8501
streamlit run phase3_chargement_affichage/tableau_de_bord.py --server.address 127.0.0.1 --client.toolbarMode viewer
```

Sous Windows (PowerShell), écrire la commande de chargement sur une seule ligne, sans `\`.

Le chargement utilise au plus 4 Go de mémoire ; `--memoire-max-go 2` pour en utiliser moins.

Pour recharger la base : arrêter le tableau de bord (Ctrl+C), relancer `charger.py` avec `--remplacer`,
puis relancer le tableau de bord. Sous Windows, une base ouverte ne peut pas être remplacée.

Avec Docker :

```bash
docker compose build phase3
docker compose run --rm phase3 python charger.py --entrepot /app/data/entrepot --controle /app/data/controle --base /app/data/dynproject3.duckdb
docker compose up tableau_de_bord           # http://127.0.0.1:8501
```

## Le tableau de bord

| Onglet | Contenu |
|---|---|
| Vue d'ensemble | chiffre d'affaires, marge, tickets, panier moyen ; évolution mensuelle ; par catégorie et par pharmacie |
| Produits | classement ABC d'une pharmacie, 20 meilleurs produits, carte de saisonnalité des catégories |
| Moyenne des ventes produit | pour un produit d'une pharmacie : ventes par semaine avec les mises en avant et la référence, ventes par mois, mises en avant, points d'attention (V2) |
| Têtes de gondole | effet estimé des têtes de gondole et des vitrines, hausse des ventes par catégorie |
| Ventes TG | pour un emplacement d'une pharmacie : vendu et référence par produit, occupation semaine par semaine, mises en avant (V2) |
| Ventes TG globales | toutes les têtes de gondole d'une pharmacie sur 3, 6, 12 ou 24 mois : CA additionnel, rentabilité, mois par mois (V2) |
| Achats et stock | unités gratuites par laboratoire, service des fournisseurs, valeur et couverture du stock |
| Risque de rupture | ruptures probables à 15, 30 et 60 jours, tuile « Couverture produits à risque » de la V2, produits les plus à risque, liste en CSV (V2) |
| Prévision des ventes | demande prévue des 4 semaines à venir, par produit, manque estimé, qualité du modèle, CSV (V2) |
| Qualité des données | résultat de la phase 1 : lignes lues, corrigées, isolées, en quarantaine |

Filtres (barre de gauche) : pharmacies, période, pharmacies test (cachées par défaut).
Les onglets repris de la V2 choisissent leur pharmacie parmi celles du filtre ; leurs calculs sont dans
`pages_html/calculs.py` (mêmes chiffres que les pages HTML et que l'API), l'affichage dans `affichage/onglets_analyses.py`.
Chaque graphique a une info-bulle au survol et un bouton « Voir les données ».

Au-delà de 30 pharmacies, le graphique « Par pharmacie » montre les 30 plus gros chiffres d'affaires ;
la liste complète est dans « Voir les données ».

### Sur un gros jeu de données

Mesures sur la même machine (4 cœurs, 15 Go de mémoire), avec un jeu fabriqué de 2 020 pharmacies
(copies d'un jeu de 101 pharmacies, 443 millions de lignes de ventes) :

| Mesure | Avant | Maintenant |
|---|---|---|
| Chargement de la base (22 Go) | 233 s, 11,7 Go de mémoire | 229 s, 2,5 Go (`--memoire-max-go 2`) |
| Ouverture du tableau de bord | 27 s | 2 s |
| Chaque clic dans le tableau de bord | 25 s | moins de 1 s |

Les réponses de l'API prennent moins de 0,5 s sur ce jeu.
Pendant un rechargement, l'ancienne et la nouvelle base sont toutes les deux sur le disque : prévoir deux fois sa taille.

## Pages HTML reprises de la V2

Cinq scripts, rangés dans `scripts/`, écrivent des pages HTML autonomes dans `data/pages_html/`, avec le design de la V2.
Une page s'ouvre dans n'importe quel navigateur, sans serveur ni connexion internet.

| Script | Page | Script V2 d'origine |
|---|---|---|
| `scripts/page_moyenne_ventes_produit.py` | moyenne des ventes d'un produit : semaines, mois, mises en avant | `moy_ventes_produit.py` |
| `scripts/page_ventes_tg.py` | ventes d'une tête de gondole ou d'une vitrine : produits, occupation | `moy_fiche_emplacement.py` |
| `scripts/page_ventes_tg_globales.py` | ventes de toutes les têtes de gondole : 3, 6, 12, 24 mois | `moy_ventes_tgs.py` |
| `scripts/page_risques_rupture.py` | risque de rupture à 15, 30, 60 jours : compteurs, tuile, tableau (+ CSV avec `--csv`) | `risque_rupture.py` et `generer_tuile.py` |
| `scripts/page_prevision_ventes.py` | prévision des 4 semaines à venir : totaux, graphique, produits avec un manque, qualité du modèle (+ CSV) | `predic_ventes.py` |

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

Options communes : `--base` (défaut `data/dynproject3.duckdb`), `--pharmacie`, `--sortie` (défaut `data/pages_html`), `--ouvrir`.
Différences avec la V2 : pas de colonne « promo » (la V3 n'a pas de données de promotion) ; le risque de rupture et la prévision sont calculés en phase 2, les scripts ne font que les afficher.

## Sécurité

* Le tableau de bord ouvre la base **en lecture seule** : il ne peut rien modifier.
* Les valeurs choisies à l'écran passent en **paramètres** dans les requêtes, jamais collées dans le SQL
  (protection contre l'injection SQL, vérifiée par test).
* Pas de HTML libre dans les pages (`unsafe_allow_html` interdit, vérifié par test).
* Le tableau de bord n'écoute que l'ordinateur local (`--server.address 127.0.0.1` ; en Docker, port ouvert sur 127.0.0.1).
* Le chargement construit la nouvelle base à côté, la vérifie (nombre de lignes de chaque table), puis la met à sa place :
  en cas d'erreur, l'ancienne base reste intacte et la base incomplète est effacée.
* La base n'est remplacée qu'avec `--remplacer`, et seulement si c'est un fichier `.duckdb`.
* Pages HTML : base en lecture seule, sans accès aux fichiers depuis le SQL ; codes vérifiés (lettres, chiffres, `_`, `-`) ;
  données rangées en JSON (jamais exécutées) ; textes écrits avec `textContent` ; aucun chargement extérieur
  (`Content-Security-Policy`). Vérifié par `tests/test_pages_html.py`.

## Organisation

| Fichier | Rôle |
|---|---|
| `charger.py` | point d'entrée du chargement, vérification des chemins |
| `chargement/chargement.py` | construction et vérification de la base |
| `tableau_de_bord.py` | pages du tableau de bord |
| `affichage/requetes.py` | toutes les requêtes SQL du tableau de bord |
| `affichage/tableaux.py` | tableaux Polars : lecture, CSV pour Excel, affichage dans le terminal |
| `affichage/graphiques.py` | graphiques (couleurs testées pour le daltonisme) |
| `affichage/onglets_analyses.py` | les 5 onglets repris de la V2 (moyenne produit, ventes TG, TG globales, rupture, prévision) |
| `affichage/tuile.py`, `affichage/modeles/tuile.html.j2` | tuile « Couverture produits à risque » de la V2 (affichée avec `st.html`, sans JavaScript) |
| `scripts/page_*.py` | les 5 scripts de pages HTML (points d'entrée) |
| `pages_html/calculs.py` | calculs des pages (mêmes règles que la V2 ; copie de `api/analyses_v2.py`, vérifiée par test) |
| `pages_html/rendu.py` | mise en page : données en JSON + modèle Jinja2 |
| `pages_html/options.py` | options communes et vérifications des scripts |
| `pages_html/modeles/` | modèles HTML (`*.html.j2`), graphiques (`*.js`), style commun |
