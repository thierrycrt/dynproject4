# Phase 3 — Comment ça marche

Ce document explique, en une page, le chargement et le tableau de bord.
Pour lancer les scripts, voir le [README](README.md).

## Vue d'ensemble

```mermaid
flowchart LR
    A[Tables Parquet<br>phase 2] --> C[charger.py]
    Q[Résumé qualité<br>phase 1] --> C
    C --> B[(dynproject3.duckdb)]
    B -- lecture seule --> T[tableau_de_bord.py]
    T --> N[Navigateur<br>127.0.0.1:8501]
```

## 1. Le chargement

1. On lit la liste des tables produites par la phase 2.
2. On construit une **nouvelle base** dans un fichier à côté (`….duckdb.en_cours`).
3. Pour chaque table, on vérifie que le nombre de lignes est celui annoncé par la phase 2.
4. On ajoute le résumé qualité de la phase 1 et la date du chargement.
5. Si tout est bon, la nouvelle base **remplace l'ancienne d'un seul coup**.
   En cas d'erreur, l'ancienne base n'est pas touchée, et la base incomplète est effacée.

La mémoire de DuckDB est limitée à 4 Go : les tables sont copiées par morceaux, quelle que soit leur taille.

Pourquoi DuckDB ? C'est une base dans un simple fichier : rien à installer ni à administrer,
et elle fonctionne pareil sous Linux et sous Windows. Elle est très rapide pour les calculs d'analyse.

## 2. Le tableau de bord

* **Une base en lecture seule**, ouverte une fois pour toutes. Chaque affichage a son propre curseur :
  plusieurs onglets du navigateur peuvent être ouverts en même temps.
* **Les filtres** (pharmacies, période) sont transmis aux requêtes en paramètres `?`.
  Une valeur bizarre, même écrite comme du SQL, reste une simple valeur.
* **Les noms des pharmacies** sont lus en une seule requête et gardés en mémoire jusqu'au prochain chargement.
* **Les requêtes** sont toutes dans `affichage/requetes.py` : une fonction par besoin, faciles à relire.
* **Les graphiques** sont dans `affichage/graphiques.py` :
  * une seule couleur quand il n'y a qu'une série ;
  * une échelle bleu → gris → rouge pour la saisonnalité (gris = mois moyen) ;
  * des barres qui partent toujours de zéro (l'effet ×1,8 est affiché en « +80 % ») ;
  * une info-bulle au survol, et les données sous chaque graphique.

## Ce que montre chaque onglet

| Onglet | Question à laquelle il répond |
|---|---|
| Vue d'ensemble | Combien vendons-nous, avec quelle marge, et où ? |
| Produits | Quels produits font le chiffre ? Quand chaque catégorie se vend-elle ? |
| Moyenne des ventes produit | Combien ce produit se vend-il, avec et sans mise en avant ? |
| Têtes de gondole | Que rapporte une mise en avant, selon l'emplacement et la catégorie ? |
| Ventes TG | Que vend cet emplacement, et mieux que sans mise en avant ? |
| Ventes TG globales | Que rapportent toutes les têtes de gondole d'une pharmacie, et lesquelles sont rentables ? |
| Achats et stock | Que rapportent les unités gratuites ? Les fournisseurs livrent-ils bien ? Le stock est-il trop lourd ? |
| Risque de rupture | Quels produits risquent de manquer dans 15, 30 ou 60 jours ? |
| Prévision des ventes | Combien va-t-on vendre les 4 prochaines semaines, et le stock suffit-il ? |
| Qualité des données | Peut-on faire confiance aux chiffres ? |

## Comment on sait que c'est juste

* Les chiffres affichés sont recalculés dans les tests à partir des tables de la phase 2 : ils doivent être égaux.
* Chaque onglet est affiché par l'outil de test de Streamlit, sans erreur, avec et sans filtre.
* Un chargement volontairement faux laisse l'ancienne base intacte.
