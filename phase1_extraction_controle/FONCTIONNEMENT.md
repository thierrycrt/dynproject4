# Phase 1 — Comment ça marche

Ce document explique, en une page, comment la phase 1 contrôle les données.
Pour lancer le script, voir le [README](README.md).

## Le principe

Chaque ligne lue reçoit **un statut** :

| Statut | Sens | Où elle va |
|---|---|---|
| PROPRE | la ligne est juste (parfois après une correction) | `propre/` |
| ISOLE | la ligne est juste mais à traiter à part (retour client) | `isoles/` |
| REJETE | la ligne est fausse | `quarantaine/`, avec la règle qui l'a arrêtée |

La **première règle** qui arrête une ligne est la seule retenue. Aucune ligne n'est perdue :
lignes lues = propres + isolées + rejetées.

## Les étapes, pour chaque table

```mermaid
flowchart LR
    A[1. Lecture en texte] --> B[2. Corrections]
    B --> C[3. Valeurs et formats]
    C --> D[4. Règles métier]
    D --> E[5. Doublons]
    E --> F[6. Références]
    F --> G[propre / isoles / quarantaine]
```

1. **Lecture** : tout est lu comme du texte. Rien n'est transformé en silence.
   On garde le fichier et le numéro de chaque ligne. Le texte exact est gardé seulement pour les lignes corrigées,
   isolées ou rejetées.
2. **Corrections** : la valeur est juste mais mal écrite. On corrige et on note la correction dans `corrections.csv`.
   * espaces en trop ;
   * code en minuscules (`ph0003` → `PH0003`) ;
   * point décimal (`13.5` → `13,5`) ;
   * même texte écrit autrement (`SOINS VISAGE`, `Avene`) → l'écriture la plus fréquente (`Soins visage`, `Avène`).
3. **Valeurs et formats** : une valeur obligatoire vide, ou un format faux (`deux` au lieu d'un nombre, date impossible).
4. **Règles métier** : date dans le futur, date hors du mois du fichier, clé EAN fausse, stock négatif,
   montant qui ne correspond pas au calcul. Un montant ou une quantité négatifs = retour client → ISOLE.
5. **Doublons** : ligne identique, puis même identifiant.
   À identifiant égal, on garde la ligne qui n'a pas eu besoin de correction, puis le premier passage en caisse,
   puis la première du fichier. Deux produits au même EAN : on garde celui que les pharmacies utilisent.
6. **Références** : un code cité doit exister dans sa table (un produit vendu doit être au catalogue).
   On ne compare qu'aux lignes gardées : si un ticket est rejeté, ses lignes le sont aussi.

Deux règles relient des tables : une réception ne peut pas dépasser la commande (SURLIVRAISON),
et un ticket dont toutes les lignes sont rejetées est rejeté (TICKET_SANS_LIGNE_VALIDE).

## Comment la mémoire reste limitée

1. **Un fichier à la fois.** Chaque fichier mensuel est lu, corrigé et contrôlé seul, puis rangé dans `en_cours/`.
2. **Les doublons.** Deux lignes identiques ont la même date, donc le même fichier : un fichier suffit.
   Un même code peut aussi apparaître dans deux mois : on cherche d'abord les codes vus dans plusieurs mois,
   puis on compare seulement ces lignes.
3. **Les références.** On cherche d'abord le code dans le même mois, ce qui suffit presque toujours.
   Le reste, par exemple une commande livrée le mois suivant, est cherché dans tous les mois.
4. **Les arrêts tardifs** (doublons, références, règles entre tables) sont notés dans la table `arrets`.
   La vue `suivi_<table>` donne le statut à jour de chaque ligne.
5. Si la mémoire ne suffit pas, DuckDB écrit le surplus sur le disque, dans `en_cours/`.

Une seule limite nouvelle : il faut un seul fichier par mois et par table. Sinon, la phase 1 s'arrête avec un message.

## L'ordre des tables

Les tables sont contrôlées dans l'ordre de leurs dépendances :
fournisseurs → produits → pharmacies → assortiment → … → commandes → réceptions → tickets → lignes de tickets.
Ainsi, quand on vérifie une référence, la table citée est déjà contrôlée.

## Comment on sait que les contrôles sont bons

* **Sur un jeu propre**, aucune ligne ne doit être arrêtée ni corrigée.
* **Sur un jeu avec erreurs**, `evaluer_controles.py` compare chaque erreur injectée par la phase 0
  à ce que la phase 1 en a fait. Résultat actuel : 100 % des erreurs bien traitées, aucune fausse alerte.
* **Avec la v3**, les résultats sont identiques : un test lance les deux versions et compare tout.
* La phase 1 **ne lit jamais** la vérité terrain : un test vérifie que le résultat est identique sans elle.
* Les fichiers source ne changent pas : leurs empreintes SHA-256 sont comparées avant et après.
