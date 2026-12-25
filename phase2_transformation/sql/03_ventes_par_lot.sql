-- =============================================================================
-- 03 — Ventes, lot par lot.
-- Ce fichier est lancé une fois par lot de pharmacies : la mémoire utilisée dépend de la
-- taille du lot, pas du nombre total de pharmacies.
-- La table lot_de_pharmacies contient les codes des pharmacies du lot en cours.
-- =============================================================================

-- Une ligne par ligne de ticket, avec les montants hors taxes et la marge estimée.
INSERT INTO fait_lignes_ventes
WITH lignes_du_lot AS (
    SELECT * FROM preparation_lignes_tickets
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
),
tickets_du_lot AS (
    SELECT code_ticket, heure_vente, mode_paiement
    FROM fait_tickets
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
)
SELECT lignes.code_ticket,
       lignes.numero_ligne,
       lignes.code_pharmacie,
       lignes.code_produit,
       lignes.date_vente,
       tickets.heure_vente,
       tickets.mode_paiement,
       lignes.quantite,
       lignes.prix_unitaire_ttc,
       lignes.remise_ttc,
       lignes.montant_ttc,
       ROUND(lignes.montant_ttc / (1 + produits.taux_tva / 100), 2)                     AS montant_ht,
       ROUND(lignes.quantite * produits.prix_achat_ht, 2)                               AS cout_achat_ht,
       ROUND(lignes.montant_ttc / (1 + produits.taux_tva / 100)
             - lignes.quantite * produits.prix_achat_ht, 2)                             AS marge_estimee_ht
FROM lignes_du_lot AS lignes
JOIN tickets_du_lot       AS tickets  ON tickets.code_ticket = lignes.code_ticket
JOIN preparation_produits AS produits ON produits.code_produit = lignes.code_produit;

-- Ventes par pharmacie, produit et jour, avec la mise en avant éventuelle ce jour-là.
INSERT INTO fait_ventes_jour
WITH ventes AS (
    SELECT code_pharmacie, code_produit, date_vente,
           SUM(quantite)                  AS quantite_vendue,
           SUM(montant_ttc)               AS montant_ttc,
           SUM(montant_ht)                AS montant_ht,
           SUM(marge_estimee_ht)          AS marge_estimee_ht,
           COUNT(DISTINCT code_ticket)    AS nombre_tickets
    FROM fait_lignes_ventes
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
    GROUP BY code_pharmacie, code_produit, date_vente
),
mises_en_avant AS (
    -- Si un produit est à la fois en tête de gondole et en vitrine, la tête de gondole l'emporte.
    SELECT ventes.code_pharmacie, ventes.code_produit, ventes.date_vente,
           MIN(diffusions.type_emplacement) AS type_mise_en_avant
    FROM ventes
    JOIN preparation_diffusions AS diffusions
      ON diffusions.code_pharmacie = ventes.code_pharmacie
     AND diffusions.code_produit   = ventes.code_produit
     AND ventes.date_vente BETWEEN diffusions.date_debut AND diffusions.date_fin
    GROUP BY ventes.code_pharmacie, ventes.code_produit, ventes.date_vente
)
SELECT ventes.*,
       mises_en_avant.type_mise_en_avant IS NOT NULL AS est_mis_en_avant,
       mises_en_avant.type_mise_en_avant
FROM ventes
LEFT JOIN mises_en_avant USING (code_pharmacie, code_produit, date_vente);
