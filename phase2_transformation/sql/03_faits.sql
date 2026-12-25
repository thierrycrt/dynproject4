-- =============================================================================
-- 03 — Tables de faits : ce qui s'est passé (tickets, achats, stock).
--      Les ventes ligne par ligne et jour par jour sont dans 03_ventes_par_lot.sql.
-- =============================================================================

-- Une ligne par ticket.
CREATE OR REPLACE TABLE fait_tickets AS
SELECT code_ticket, code_pharmacie, date_vente, heure_vente,
       CAST(LEFT(heure_vente, 2) AS INTEGER) AS heure,
       nombre_lignes, nombre_articles, remise_ttc, montant_ttc, mode_paiement
FROM preparation_tickets;

-- Une ligne par ligne de commande, avec ce qui a été reçu.
CREATE OR REPLACE TABLE fait_achats AS
SELECT commandes.code_commande,
       lignes.numero_ligne,
       commandes.code_pharmacie,
       commandes.code_fournisseur,
       lignes.code_produit,
       commandes.date_commande,
       receptions.date_reception,
       DATE_DIFF('day', commandes.date_commande, receptions.date_reception) AS delai_livraison_jours,
       lignes.quantite_commandee,
       lignes.unites_gratuites_prevues,
       receptions.quantite_recue,
       receptions.unites_gratuites_recues,
       receptions.motif_ecart,
       receptions.date_reception IS NULL                                     AS est_en_attente,
       lignes.prix_achat_ht,
       ROUND(receptions.quantite_recue * lignes.prix_achat_ht, 2)             AS valeur_recue_ht,
       ROUND(receptions.unites_gratuites_recues * lignes.prix_achat_ht, 2)    AS valeur_unites_gratuites_ht
FROM preparation_lignes_commande AS lignes
JOIN preparation_commandes AS commandes ON commandes.code_commande = lignes.code_commande
LEFT JOIN preparation_lignes_reception AS receptions
       ON receptions.code_commande = lignes.code_commande
      AND receptions.numero_ligne  = lignes.numero_ligne;

-- Stock de fin de mois, valorisé au prix d'achat.
CREATE OR REPLACE TABLE fait_stock_fin_de_mois AS
SELECT inventaires.code_pharmacie,
       inventaires.code_produit,
       inventaires.date_inventaire,
       strftime(inventaires.date_inventaire, '%Y-%m')                 AS mois,
       inventaires.quantite_en_stock,
       ROUND(inventaires.quantite_en_stock * produits.prix_achat_ht, 2) AS valeur_stock_ht
FROM preparation_inventaires AS inventaires
JOIN preparation_produits AS produits ON produits.code_produit = inventaires.code_produit;

CREATE OR REPLACE TABLE fait_demarque AS
SELECT demarque.code_pharmacie, demarque.code_produit, demarque.date_demarque, demarque.quantite, demarque.motif,
       ROUND(demarque.quantite * produits.prix_achat_ht, 2) AS valeur_perdue_ht
FROM preparation_demarque AS demarque
JOIN preparation_produits AS produits ON produits.code_produit = demarque.code_produit;

-- Ventes perdues : unités demandées mais pas servies, faute de stock.
-- Le chiffre d'affaires perdu est estimé au prix public conseillé.
CREATE OR REPLACE TABLE fait_manquants AS
SELECT manquants.code_pharmacie, manquants.code_produit, manquants.date_manquant, manquants.quantite_non_servie,
       ROUND(manquants.quantite_non_servie * produits.prix_public_conseille_ttc, 2) AS chiffre_affaires_perdu_estime_ttc
FROM preparation_manquants AS manquants
JOIN preparation_produits AS produits ON produits.code_produit = manquants.code_produit;

CREATE OR REPLACE TABLE fait_diffusions AS
SELECT code_diffusion, code_pharmacie, code_emplacement, type_emplacement, code_produit,
       date_debut, date_fin, nombre_semaines, code_campagne
FROM preparation_diffusions;

-- Les deux tables des ventes : créées vides ici, remplies lot par lot dans 03_ventes_par_lot.sql.
CREATE OR REPLACE TABLE fait_lignes_ventes (
    code_ticket       VARCHAR,
    numero_ligne      INTEGER,
    code_pharmacie    VARCHAR,
    code_produit      VARCHAR,
    date_vente        DATE,
    heure_vente       VARCHAR,
    mode_paiement     VARCHAR,
    quantite          INTEGER,
    prix_unitaire_ttc DOUBLE,
    remise_ttc        DOUBLE,
    montant_ttc       DOUBLE,
    montant_ht        DOUBLE,
    cout_achat_ht     DOUBLE,
    marge_estimee_ht  DOUBLE
);

CREATE OR REPLACE TABLE fait_ventes_jour (
    code_pharmacie     VARCHAR,
    code_produit       VARCHAR,
    date_vente         DATE,
    quantite_vendue    HUGEINT,
    montant_ttc        DOUBLE,
    montant_ht         DOUBLE,
    marge_estimee_ht   DOUBLE,
    nombre_tickets     BIGINT,
    est_mis_en_avant   BOOLEAN,
    type_mise_en_avant VARCHAR
);
