-- =============================================================================
-- 01 — Préparation : on donne à chaque colonne son vrai type.
-- Les vues brut_* lisent directement les fichiers propres de la phase 1 (du texte).
-- Les tables preparation_* contiennent les mêmes données, typées.
-- Les tickets et leurs lignes sont très nombreux : ce sont des vues, pour ne pas les copier deux fois.
-- =============================================================================

-- Texte « 12,5 » -> nombre 12.5
CREATE OR REPLACE MACRO en_decimal(texte) AS CAST(REPLACE(texte, ',', '.') AS DOUBLE);

CREATE OR REPLACE TABLE preparation_fournisseurs AS
SELECT code_fournisseur,
       raison_sociale,
       type_fournisseur,
       CAST(delai_livraison_jours AS INTEGER) AS delai_livraison_jours
FROM brut_fournisseurs;

CREATE OR REPLACE TABLE preparation_produits AS
SELECT code_produit,
       code_ean13,
       categorie,
       en_decimal(taux_tva)                  AS taux_tva,
       marque,
       libelle,
       contenance,
       en_decimal(prix_achat_ht)             AS prix_achat_ht,
       en_decimal(prix_public_conseille_ttc) AS prix_public_conseille_ttc,
       CAST(unites_par_colis AS INTEGER)     AS unites_par_colis,
       code_laboratoire,
       CAST(date_creation AS DATE)           AS date_creation
FROM brut_produits;

CREATE OR REPLACE TABLE preparation_pharmacies AS
SELECT code_pharmacie,
       nom_pharmacie,
       code_postal,
       ville,
       region,
       typologie,
       taille,
       CAST(surface_m2 AS INTEGER)              AS surface_m2,
       CAST(nombre_tetes_de_gondole AS INTEGER) AS nombre_tetes_de_gondole,
       CAST(nombre_vitrines AS INTEGER)         AS nombre_vitrines,
       code_grossiste_principal,
       est_pharmacie_test = 'True'              AS est_pharmacie_test
FROM brut_pharmacies;

CREATE OR REPLACE TABLE preparation_emplacements AS
SELECT code_emplacement, code_pharmacie, type_emplacement, libelle_emplacement
FROM brut_emplacements;

CREATE OR REPLACE TABLE preparation_assortiment AS
SELECT code_pharmacie, code_produit, code_fournisseur_habituel,
       CAST(stock_cible_initial AS INTEGER) AS stock_cible_initial
FROM brut_assortiment;

CREATE OR REPLACE TABLE preparation_diffusions AS
SELECT code_diffusion,
       code_pharmacie,
       code_emplacement,
       type_emplacement,
       code_produit,
       CAST(date_debut AS DATE)          AS date_debut,
       CAST(date_fin AS DATE)            AS date_fin,
       CAST(nombre_semaines AS INTEGER)  AS nombre_semaines,
       NULLIF(code_campagne, '')         AS code_campagne
FROM brut_diffusions;

CREATE OR REPLACE TABLE preparation_inventaires AS
SELECT code_pharmacie, code_produit,
       CAST(date_inventaire AS DATE)      AS date_inventaire,
       CAST(quantite_en_stock AS INTEGER) AS quantite_en_stock
FROM brut_inventaires;

-- Demandes non servies (stock vide), notées au comptoir.
CREATE OR REPLACE TABLE preparation_manquants AS
SELECT code_pharmacie,
       CAST(date_manquant AS DATE)          AS date_manquant,
       code_produit,
       CAST(quantite_non_servie AS INTEGER) AS quantite_non_servie
FROM brut_manquants;

CREATE OR REPLACE TABLE preparation_demarque AS
SELECT code_pharmacie,
       CAST(date_demarque AS DATE) AS date_demarque,
       code_produit,
       CAST(quantite AS INTEGER)   AS quantite,
       motif
FROM brut_demarque;

CREATE OR REPLACE TABLE preparation_commandes AS
SELECT code_commande, code_pharmacie, code_fournisseur,
       CAST(date_commande AS DATE)         AS date_commande,
       CAST(date_livraison_prevue AS DATE) AS date_livraison_prevue
FROM brut_commandes;

CREATE OR REPLACE TABLE preparation_lignes_commande AS
SELECT code_commande,
       CAST(numero_ligne AS INTEGER)            AS numero_ligne,
       code_produit,
       CAST(quantite_commandee AS INTEGER)      AS quantite_commandee,
       CAST(unites_gratuites_prevues AS INTEGER) AS unites_gratuites_prevues,
       en_decimal(prix_achat_ht)                AS prix_achat_ht
FROM brut_lignes_commande;

CREATE OR REPLACE TABLE preparation_lignes_reception AS
SELECT code_commande,
       CAST(numero_ligne AS INTEGER)             AS numero_ligne,
       CAST(date_reception AS DATE)              AS date_reception,
       CAST(quantite_recue AS INTEGER)           AS quantite_recue,
       CAST(unites_gratuites_recues AS INTEGER)  AS unites_gratuites_recues,
       NULLIF(motif_ecart, '')                   AS motif_ecart
FROM brut_lignes_reception;

CREATE OR REPLACE VIEW preparation_tickets AS
SELECT code_ticket,
       code_pharmacie,
       CAST(date_vente AS DATE)           AS date_vente,
       heure_vente,
       CAST(nombre_lignes AS INTEGER)     AS nombre_lignes,
       CAST(nombre_articles AS INTEGER)   AS nombre_articles,
       en_decimal(remise_ttc)             AS remise_ttc,
       en_decimal(montant_ttc)            AS montant_ttc,
       mode_paiement
FROM brut_tickets;

CREATE OR REPLACE VIEW preparation_lignes_tickets AS
SELECT code_ticket,
       CAST(numero_ligne AS INTEGER) AS numero_ligne,
       code_produit,
       CAST(quantite AS INTEGER)     AS quantite,
       en_decimal(prix_unitaire_ttc) AS prix_unitaire_ttc,
       en_decimal(remise_ttc)        AS remise_ttc,
       en_decimal(montant_ttc)       AS montant_ttc,
       CAST(date_vente AS DATE)      AS date_vente,
       code_pharmacie
FROM brut_lignes_tickets;

-- Stock au premier jour, unités offertes par les laboratoires, prix de vente de chaque année.
-- Servent à recalculer le stock de chaque semaine (07_semaines.sql) et aux analyses reprises de la V2.
CREATE OR REPLACE TABLE preparation_stock_initial AS
SELECT code_pharmacie, code_produit,
       CAST(date_stock AS DATE)           AS date_stock,
       CAST(quantite_en_stock AS INTEGER) AS quantite_en_stock
FROM brut_stock_initial;

CREATE OR REPLACE TABLE preparation_dotations AS
SELECT code_pharmacie, code_produit,
       CAST(date_reception AS DATE) AS date_reception,
       CAST(quantite AS INTEGER)    AS quantite,
       NULLIF(code_campagne, '')    AS code_campagne
FROM brut_dotations_gratuites;

CREATE OR REPLACE TABLE preparation_tarifs AS
SELECT code_pharmacie, code_produit,
       CAST(annee AS INTEGER)     AS annee,
       en_decimal(prix_vente_ttc) AS prix_vente_ttc
FROM brut_tarifs_vente;
