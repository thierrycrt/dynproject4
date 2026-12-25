-- =============================================================================
-- 07 — Ventes et stock par semaine : la base des analyses reprises de la V2
--      (fiche produit, fiche emplacement, parc, prévision, risque de rupture).
-- Une semaine = du lundi au samedi (le dimanche est fermé). Elle est désignée par son lundi.
-- Seules les semaines complètes sont gardées.
-- =============================================================================

-- Les semaines complètes de la période.
CREATE OR REPLACE TABLE preparation_semaines AS
WITH bornes AS (
    SELECT DATE_TRUNC('week', MIN(date_vente))::DATE AS premier_lundi,
           -- Dernière semaine complète : son samedi tombe au plus tard le dernier jour de vente.
           (DATE_TRUNC('week', MAX(date_vente) + INTERVAL 1 DAY) - INTERVAL 7 DAY)::DATE AS dernier_lundi
    FROM preparation_tickets
)
SELECT CAST(lundi AS DATE) AS semaine
FROM bornes, generate_series(premier_lundi, dernier_lundi, INTERVAL 7 DAY) AS serie(lundi);

-- Une ligne par pharmacie, produit et semaine : créée vide ici, remplie lot par lot
-- dans 07_semaines_par_lot.sql.
CREATE OR REPLACE TABLE fait_ventes_stock_semaine (
    code_pharmacie       VARCHAR,
    code_produit         VARCHAR,
    semaine              DATE,
    stock_debut          INTEGER,
    quantite_recue       INTEGER,
    demande              INTEGER,
    quantite_vendue      INTEGER,
    ventes_perdues       INTEGER,
    quantite_demarque    INTEGER,
    stock_fin            INTEGER,
    quantite_commandee   INTEGER,
    en_cours_fournisseur INTEGER,
    est_en_rupture       BOOLEAN,
    montant_ttc          DOUBLE
);

-- Une ligne par diffusion et par semaine diffusée (une diffusion de 3 semaines donne 3 lignes).
-- Les semaines après la fin des données sont écartées.
CREATE OR REPLACE TABLE fait_diffusions_semaine AS
SELECT diffusions.code_diffusion, diffusions.code_pharmacie, diffusions.code_emplacement,
       diffusions.type_emplacement, diffusions.code_produit, diffusions.code_campagne,
       CAST(diffusions.date_debut + INTERVAL (numero_semaine * 7) DAY AS DATE) AS semaine
FROM preparation_diffusions AS diffusions,
     generate_series(0, diffusions.nombre_semaines - 1) AS serie(numero_semaine)
WHERE CAST(diffusions.date_debut + INTERVAL (numero_semaine * 7) DAY AS DATE)
      <= (SELECT MAX(semaine) FROM preparation_semaines);

-- Commandes regroupées par produit et par semaine : servent au risque de rupture (étape en Python).
CREATE OR REPLACE TABLE preparation_commandes_semaine AS
SELECT achats.code_pharmacie, achats.code_produit,
       achats.code_produit || '-' || strftime(DATE_TRUNC('week', achats.date_commande), '%Y%m%d') AS numero_commande,
       DATE_TRUNC('week', achats.date_commande)::DATE                            AS semaine_commande,
       assortiment.code_fournisseur_habituel                                     AS code_fournisseur,
       SUM(achats.quantite_commandee)                                            AS quantite_commandee,
       MAX(achats.date_commande + fournisseurs.delai_livraison_jours)            AS date_reception_prevue,
       BOOL_AND(achats.date_reception IS NOT NULL)                               AS est_recue,
       MAX(achats.date_reception)                                                AS date_reception,
       -- 0 = le fournisseur n'a rien livré : la commande est perdue.
       SUM(COALESCE(achats.quantite_recue, 0))                                   AS quantite_recue
FROM fait_achats AS achats
JOIN dim_fournisseur AS fournisseurs ON fournisseurs.code_fournisseur = achats.code_fournisseur
JOIN dim_assortiment AS assortiment ON assortiment.code_pharmacie = achats.code_pharmacie
                                   AND assortiment.code_produit = achats.code_produit
GROUP BY achats.code_pharmacie, achats.code_produit, DATE_TRUNC('week', achats.date_commande),
         assortiment.code_fournisseur_habituel
ORDER BY achats.code_pharmacie, achats.code_produit, semaine_commande;
