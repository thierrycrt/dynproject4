# Phase 2 — Comment ça marche

Ce document explique, en une page, comment la phase 2 transforme les données.
Pour lancer le script, voir le [README](README.md).

## Les étapes

```mermaid
flowchart LR
    A[Tables propres<br>phase 1] --> B[01 Typage]
    B --> C[02 Dimensions]
    C --> D[03 Faits]
    D --> E[04 à 06 Analyses]
    E --> F[Parquet + CSV]
```

1. **Lecture** : DuckDB lit directement les fichiers Parquet propres de la phase 1, sans les copier.
   Il n'a pas le droit de toucher aux autres fichiers.
2. **Typage** (`01_preparation.sql`) : chaque colonne reçoit son type (date, entier, nombre), de façon visible.
3. **Dimensions** (`02_dimensions.sql`) : calendrier, produits, pharmacies, fournisseurs, emplacements.
4. **Faits** (`03_faits.sql`, puis `03_ventes_par_lot.sql`) : ventes (ligne, ticket, jour), achats, stock,
   démarque, mises en avant.
5. **Analyses** (`04` à `06`) : des tables prêtes à afficher.
6. **Semaines** (`07_semaines.sql`, puis `07_semaines_par_lot.sql`) : ventes, manquants et stock de chaque produit, semaine par semaine.
7. **Analyses reprises de la V2**, en Python, une pharmacie à la fois et sur plusieurs cœurs (sans accès aux fichiers) :
   * `reference_mises_en_avant.py` : ventes attendues sans tête de gondole ni vitrine (l'an dernier × tendance) ;
   * `prevision.py` : prévision des 4 prochaines semaines (gradient boosting, un modèle par pharmacie),
     comparée à trois méthodes simples sur les 26 dernières semaines ;
   * `risque_rupture.py` : probabilité de rupture à 15, 30 et 60 jours (1 000 scénarios simulés par produit).
8. **Export** : Parquet pour tout, CSV en plus pour les analyses.

## Tenir sur un gros jeu de données

La mémoire ne doit pas dépendre du nombre de pharmacies. Trois moyens :

* **Par lots** : les fichiers SQL dont le nom finit par `_par_lot` sont lancés une fois par lot de 50 pharmacies.
  La table `lot_de_pharmacies` contient le lot en cours.
* **Une pharmacie à la fois** en Python : chaque processus lit une pharmacie, calcule, rend ses résultats, puis passe
  à la suivante. Il y a un processus par cœur. Les processus lisent la base de travail ; le programme principal écrit.
* **Mémoire limitée** : au-delà de sa limite, DuckDB écrit le surplus dans `surplus_memoire/`, effacé à la fin.

Le résultat ne dépend ni de la taille des lots, ni du nombre de processus : c'est vérifié par les tests.
Les tirages au hasard du risque de rupture partent du même nombre pour chaque pharmacie, et les commandes sont lues
dans un ordre fixe : deux lancements donnent les mêmes probabilités.

## Le schéma en étoile

Au centre, les **faits** : ce qui s'est passé, avec des montants et des quantités.
Autour, les **dimensions** : ce qui permet de filtrer et regrouper.

```mermaid
flowchart TB
    V[fait_ventes_jour] --- P[dim_produit]
    V --- PH[dim_pharmacie]
    V --- D[dim_date]
    A[fait_achats] --- P
    A --- PH
    A --- F[dim_fournisseur]
    S[fait_stock_fin_de_mois] --- P
    S --- PH
```

## L'analyse la plus importante : l'effet des têtes de gondole

Les tickets ne disent pas si un produit était en tête de gondole. Il faut donc estimer
**combien il se serait vendu sans**. C'est une analyse contrefactuelle, par « différence de différences » :

1. **Avant** : rythme de vente du produit dans la pharmacie, sur les 28 jours précédents.
2. **Témoins** : le même produit, aux mêmes dates, dans les pharmacies qui ne le mettent pas en avant.
   Leur évolution entre « avant » et « pendant » mesure la saison et la tendance.
   Pour aller vite : ventes des témoins = ventes de toutes les pharmacies − ventes de celles qui le mettent en avant.
3. **Ventes attendues sans mise en avant** = rythme avant × jours pendant × évolution des témoins.
4. **Effet** = ventes réelles ÷ ventes attendues. Exemple : 1,8 = +80 %.

Précautions :
* on écarte une diffusion si la période « avant » contient déjà une mise en avant du même produit,
  ou la semaine de creux qui suit (les clients ont déjà acheté) ;
* une vitrine montre souvent un produit déjà en tête de gondole : on sépare `VITRINE_SEULE`
  et `VITRINE_ET_TETE_DE_GONDOLE`, sinon on attribuerait à la vitrine l'effet de la tête de gondole ;
* l'effet moyen est un rapport de sommes : les gros vendeurs pèsent plus que les petits.

## Comment on sait que c'est juste

* **Cohérence** : le chiffre d'affaires est le même dans les lignes, les ventes du jour et les ventes mensuelles.
* **Pharmacie test** : son effet tête de gondole est exactement ×2. L'analyse retrouve ×2,05.
* **Vérité terrain** : sur les 20 pharmacies réelles, l'effet estimé (×1,80) est à 0,5 % de l'effet réel (×1,81).
  Diffusion par diffusion, l'estimation est bruitée (peu de ventes par produit) : il faut regarder les moyennes.
