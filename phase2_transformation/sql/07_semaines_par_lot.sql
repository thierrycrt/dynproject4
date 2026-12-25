-- =============================================================================
-- 07 — Ventes et stock par semaine, lot par lot.
-- Ce fichier est lancé une fois par lot de pharmacies (table lot_de_pharmacies),
-- pour limiter la mémoire utilisée.
-- =============================================================================

-- Une ligne par pharmacie, produit de l'assortiment et semaine complète, même sans vente.
--   demande      = ventes + manquants (unités demandées mais pas servies)
--   rupture      = au moins un manquant dans la semaine
--   stock_fin    = stock initial + entrées (réceptions, unités gratuites, dotations) - ventes - démarque
--   en_cours_fournisseur = unités commandées et pas encore reçues
INSERT INTO fait_ventes_stock_semaine
WITH grille AS (
    SELECT assortiment.code_pharmacie, assortiment.code_produit, semaines.semaine
    FROM preparation_assortiment AS assortiment, preparation_semaines AS semaines
    WHERE assortiment.code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
),
ventes AS (
    SELECT code_pharmacie, code_produit, DATE_TRUNC('week', date_vente)::DATE AS semaine,
           SUM(quantite_vendue) AS quantite_vendue, SUM(montant_ttc) AS montant_ttc
    FROM fait_ventes_jour
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
    GROUP BY ALL
),
manquants AS (
    SELECT code_pharmacie, code_produit, DATE_TRUNC('week', date_manquant)::DATE AS semaine,
           SUM(quantite_non_servie) AS ventes_perdues
    FROM preparation_manquants
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
    GROUP BY ALL
),
lignes_achats AS (
    SELECT code_pharmacie, code_produit, date_commande, quantite_commandee, date_reception,
           quantite_recue + unites_gratuites_recues AS quantite_entree
    FROM fait_achats
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
),
entrees AS (
    SELECT code_pharmacie, code_produit, DATE_TRUNC('week', date_reception)::DATE AS semaine, quantite_entree AS quantite
    FROM lignes_achats WHERE date_reception IS NOT NULL
    UNION ALL
    SELECT code_pharmacie, code_produit, DATE_TRUNC('week', date_reception)::DATE, quantite
    FROM preparation_dotations
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
),
entrees_par_semaine AS (
    SELECT code_pharmacie, code_produit, semaine, SUM(quantite) AS quantite_recue FROM entrees GROUP BY ALL
),
demarque AS (
    SELECT code_pharmacie, code_produit, DATE_TRUNC('week', date_demarque)::DATE AS semaine,
           SUM(quantite) AS quantite_demarque
    FROM preparation_demarque
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
    GROUP BY ALL
),
commandes AS (
    SELECT code_pharmacie, code_produit, DATE_TRUNC('week', date_commande)::DATE AS semaine,
           SUM(quantite_commandee) AS quantite_commandee
    FROM lignes_achats GROUP BY ALL
),
commandes_recues AS (
    -- Quantité commandée des lignes reçues, à la semaine de réception : elle quitte l'en-cours.
    SELECT code_pharmacie, code_produit, DATE_TRUNC('week', date_reception)::DATE AS semaine,
           SUM(quantite_commandee) AS quantite_commandee_recue
    FROM lignes_achats WHERE date_reception IS NOT NULL GROUP BY ALL
),
stock_initial AS (
    SELECT code_pharmacie, code_produit, quantite_en_stock
    FROM preparation_stock_initial
    WHERE code_pharmacie IN (SELECT code_pharmacie FROM lot_de_pharmacies)
),
semaines_remplies AS (
    SELECT grille.code_pharmacie, grille.code_produit, grille.semaine,
           COALESCE(ventes.quantite_vendue, 0)                     AS quantite_vendue,
           ROUND(COALESCE(ventes.montant_ttc, 0), 2)               AS montant_ttc,
           COALESCE(manquants.ventes_perdues, 0)                   AS ventes_perdues,
           COALESCE(entrees_par_semaine.quantite_recue, 0)         AS quantite_recue,
           COALESCE(demarque.quantite_demarque, 0)                 AS quantite_demarque,
           COALESCE(commandes.quantite_commandee, 0)               AS quantite_commandee,
           COALESCE(commandes_recues.quantite_commandee_recue, 0)  AS quantite_commandee_recue,
           COALESCE(stock_initial.quantite_en_stock, 0)            AS stock_initial
    FROM grille
    LEFT JOIN ventes              USING (code_pharmacie, code_produit, semaine)
    LEFT JOIN manquants           USING (code_pharmacie, code_produit, semaine)
    LEFT JOIN entrees_par_semaine USING (code_pharmacie, code_produit, semaine)
    LEFT JOIN demarque            USING (code_pharmacie, code_produit, semaine)
    LEFT JOIN commandes           USING (code_pharmacie, code_produit, semaine)
    LEFT JOIN commandes_recues    USING (code_pharmacie, code_produit, semaine)
    LEFT JOIN stock_initial       USING (code_pharmacie, code_produit)
),
avec_stock AS (
    SELECT *,
           stock_initial + SUM(quantite_recue - quantite_vendue - quantite_demarque)
               OVER (PARTITION BY code_pharmacie, code_produit ORDER BY semaine) AS stock_fin,
           SUM(quantite_commandee - quantite_commandee_recue)
               OVER (PARTITION BY code_pharmacie, code_produit ORDER BY semaine) AS en_cours_fournisseur
    FROM semaines_remplies
)
SELECT code_pharmacie, code_produit, semaine,
       CAST(stock_fin - quantite_recue + quantite_vendue + quantite_demarque AS INTEGER) AS stock_debut,
       CAST(quantite_recue AS INTEGER)                    AS quantite_recue,
       CAST(quantite_vendue + ventes_perdues AS INTEGER)  AS demande,
       CAST(quantite_vendue AS INTEGER)                   AS quantite_vendue,
       CAST(ventes_perdues AS INTEGER)                    AS ventes_perdues,
       CAST(quantite_demarque AS INTEGER)                 AS quantite_demarque,
       CAST(stock_fin AS INTEGER)                         AS stock_fin,
       CAST(quantite_commandee AS INTEGER)                AS quantite_commandee,
       CAST(en_cours_fournisseur AS INTEGER)              AS en_cours_fournisseur,
       ventes_perdues > 0                                 AS est_en_rupture,
       montant_ttc
FROM avec_stock
ORDER BY code_pharmacie, code_produit, semaine;
