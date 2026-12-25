-- =============================================================================
-- 05 — Effet des têtes de gondole et des vitrines (analyse contrefactuelle).
--
-- Question : combien le produit se serait-il vendu SANS la mise en avant ?
-- Méthode (« différence de différences ») pour chaque diffusion :
--   1. rythme de vente du produit dans la pharmacie pendant les 28 jours AVANT ;
--   2. évolution du même produit, sur les mêmes dates, dans les pharmacies TÉMOINS
--      (qui ne le mettent pas en avant) : elle corrige la saison et la tendance ;
--   3. ventes attendues sans mise en avant = rythme avant × jours pendant × évolution des témoins ;
--   4. effet estimé = ventes réelles / ventes attendues (1,8 = +80 %).
-- =============================================================================

CREATE OR REPLACE TABLE analyse_effet_mises_en_avant AS
WITH diffusions AS (
    SELECT code_diffusion, code_pharmacie, code_produit, type_emplacement, code_campagne,
           date_debut, date_fin,
           date_debut - INTERVAL 28 DAY AS debut_avant,
           date_debut - INTERVAL 1 DAY  AS fin_avant,
           -- Une vitrine montre souvent un produit déjà en tête de gondole au même moment :
           -- son effet propre ne peut alors pas être séparé de celui de la tête de gondole.
           CASE WHEN type_emplacement = 'TETE_DE_GONDOLE' THEN 'TETE_DE_GONDOLE'
                WHEN EXISTS (
                    SELECT 1 FROM fait_diffusions AS tete
                    WHERE tete.type_emplacement = 'TETE_DE_GONDOLE'
                      AND tete.code_pharmacie = fait_diffusions.code_pharmacie
                      AND tete.code_produit   = fait_diffusions.code_produit
                      AND tete.date_debut <= fait_diffusions.date_fin
                      AND tete.date_fin   >= fait_diffusions.date_debut)
                THEN 'VITRINE_ET_TETE_DE_GONDOLE'
                ELSE 'VITRINE_SEULE' END AS exposition
    FROM fait_diffusions
),
-- La période « avant » ne doit pas contenir une autre mise en avant du même produit,
-- ni la semaine de creux qui suit (les clients ont déjà acheté).
diffusions_comparables AS (
    SELECT diffusions.*
    FROM diffusions
    WHERE NOT EXISTS (
        SELECT 1 FROM fait_diffusions AS autre
        WHERE autre.code_pharmacie = diffusions.code_pharmacie
          AND autre.code_produit   = diffusions.code_produit
          AND autre.code_diffusion <> diffusions.code_diffusion
          AND autre.date_debut < diffusions.date_debut
          AND autre.date_fin + INTERVAL 7 DAY >= diffusions.debut_avant
    )
),
jours_ouverts AS (
    SELECT diffusions.code_diffusion,
           COUNT(*) FILTER (WHERE calendrier.date_jour BETWEEN diffusions.date_debut AND diffusions.date_fin) AS jours_pendant,
           COUNT(*) FILTER (WHERE calendrier.date_jour BETWEEN diffusions.debut_avant AND diffusions.fin_avant) AS jours_avant
    FROM diffusions_comparables AS diffusions
    JOIN dim_date AS calendrier
      ON calendrier.date_jour BETWEEN diffusions.debut_avant AND diffusions.date_fin
     AND calendrier.est_ouvert
    GROUP BY diffusions.code_diffusion
),
ventes_pharmacie AS (
    SELECT diffusions.code_diffusion,
           COALESCE(SUM(ventes.quantite_vendue) FILTER (WHERE ventes.date_vente >= diffusions.date_debut), 0) AS ventes_pendant,
           COALESCE(SUM(ventes.quantite_vendue) FILTER (WHERE ventes.date_vente <  diffusions.date_debut), 0) AS ventes_avant
    FROM diffusions_comparables AS diffusions
    LEFT JOIN fait_ventes_jour AS ventes
      ON ventes.code_pharmacie = diffusions.code_pharmacie
     AND ventes.code_produit   = diffusions.code_produit
     AND ventes.date_vente BETWEEN diffusions.debut_avant AND diffusions.date_fin
    GROUP BY diffusions.code_diffusion
),
-- Témoins : pharmacies réelles qui vendent le produit et ne le mettent pas en avant
-- entre le début de la période « avant » et la fin de la diffusion (creux compris).
-- Il serait trop long de lire les ventes de chaque témoin pour chaque diffusion. On calcule donc :
--   ventes des témoins = ventes de toutes les pharmacies réelles - ventes des pharmacies écartées.
-- La pharmacie de la diffusion met le produit en avant : elle fait toujours partie des écartées.
-- Deux diffusions du même produit aux mêmes dates ont les mêmes témoins : un seul calcul par période.
periodes AS (
    SELECT DISTINCT code_produit, date_debut, date_fin, debut_avant
    FROM diffusions_comparables
),
assortiment_reel AS (
    SELECT assortiment.code_produit, assortiment.code_pharmacie
    FROM preparation_assortiment AS assortiment
    JOIN dim_pharmacie AS pharmacies ON pharmacies.code_pharmacie = assortiment.code_pharmacie
    WHERE NOT pharmacies.est_pharmacie_test
),
nombre_de_vendeurs AS (
    SELECT code_produit, COUNT(*) AS nombre_pharmacies
    FROM assortiment_reel
    GROUP BY code_produit
),
ventes_reelles AS (
    -- Seulement les produits mis en avant au moins une fois.
    SELECT ventes.code_produit, ventes.code_pharmacie, ventes.date_vente, ventes.quantite_vendue
    FROM fait_ventes_jour AS ventes
    JOIN assortiment_reel USING (code_produit, code_pharmacie)
    WHERE ventes.code_produit IN (SELECT code_produit FROM periodes)
),
ventes_reelles_par_jour AS (
    SELECT code_produit, date_vente, SUM(quantite_vendue) AS quantite_vendue
    FROM ventes_reelles
    GROUP BY code_produit, date_vente
),
ventes_toutes_pharmacies AS (
    SELECT periodes.code_produit, periodes.date_debut, periodes.date_fin,
           COALESCE(SUM(ventes.quantite_vendue) FILTER (WHERE ventes.date_vente >= periodes.date_debut), 0) AS ventes_pendant,
           COALESCE(SUM(ventes.quantite_vendue) FILTER (WHERE ventes.date_vente <  periodes.date_debut), 0) AS ventes_avant
    FROM periodes
    LEFT JOIN ventes_reelles_par_jour AS ventes
      ON ventes.code_produit = periodes.code_produit
     AND ventes.date_vente BETWEEN periodes.debut_avant AND periodes.date_fin
    GROUP BY periodes.code_produit, periodes.date_debut, periodes.date_fin
),
pharmacies_ecartees AS (
    SELECT DISTINCT periodes.code_produit, periodes.date_debut, periodes.date_fin, periodes.debut_avant,
           autre.code_pharmacie
    FROM periodes
    JOIN fait_diffusions AS autre
      ON autre.code_produit = periodes.code_produit
     AND autre.date_debut <= periodes.date_fin
     AND autre.date_fin + INTERVAL 7 DAY >= periodes.debut_avant
    JOIN assortiment_reel
      ON assortiment_reel.code_produit   = autre.code_produit
     AND assortiment_reel.code_pharmacie = autre.code_pharmacie
),
nombre_d_ecartees AS (
    SELECT code_produit, date_debut, date_fin, COUNT(*) AS nombre_pharmacies
    FROM pharmacies_ecartees
    GROUP BY code_produit, date_debut, date_fin
),
ventes_ecartees AS (
    SELECT ecartees.code_produit, ecartees.date_debut, ecartees.date_fin,
           COALESCE(SUM(ventes.quantite_vendue) FILTER (WHERE ventes.date_vente >= ecartees.date_debut), 0) AS ventes_pendant,
           COALESCE(SUM(ventes.quantite_vendue) FILTER (WHERE ventes.date_vente <  ecartees.date_debut), 0) AS ventes_avant
    FROM pharmacies_ecartees AS ecartees
    JOIN ventes_reelles AS ventes
      ON ventes.code_produit   = ecartees.code_produit
     AND ventes.code_pharmacie = ecartees.code_pharmacie
     AND ventes.date_vente BETWEEN ecartees.debut_avant AND ecartees.date_fin
    GROUP BY ecartees.code_produit, ecartees.date_debut, ecartees.date_fin
),
ventes_temoins AS (
    SELECT code_produit, date_debut, date_fin,
           vendeurs.nombre_pharmacies - COALESCE(nombre_ecartees.nombre_pharmacies, 0) AS nombre_pharmacies_temoins,
           toutes.ventes_pendant - COALESCE(ecartees.ventes_pendant, 0)                AS temoins_pendant,
           toutes.ventes_avant   - COALESCE(ecartees.ventes_avant, 0)                  AS temoins_avant
    FROM ventes_toutes_pharmacies AS toutes
    JOIN nombre_de_vendeurs AS vendeurs USING (code_produit)
    LEFT JOIN nombre_d_ecartees AS nombre_ecartees USING (code_produit, date_debut, date_fin)
    LEFT JOIN ventes_ecartees   AS ecartees        USING (code_produit, date_debut, date_fin)
    -- Sans aucun témoin, la diffusion garde des colonnes « témoins » vides.
    WHERE vendeurs.nombre_pharmacies > COALESCE(nombre_ecartees.nombre_pharmacies, 0)
),
calcul AS (
    SELECT diffusions.code_diffusion, diffusions.code_pharmacie, diffusions.code_produit, diffusions.type_emplacement,
           diffusions.exposition, diffusions.code_campagne, diffusions.date_debut, diffusions.date_fin,
           jours_ouverts.jours_pendant, jours_ouverts.jours_avant,
           ventes_pharmacie.ventes_pendant, ventes_pharmacie.ventes_avant,
           COALESCE(ventes_temoins.nombre_pharmacies_temoins, 0) AS nombre_pharmacies_temoins,
           ventes_temoins.temoins_pendant, ventes_temoins.temoins_avant,
           -- Évolution chez les témoins, par jour ouvert. 1 si les témoins ne vendent pas assez pour la mesurer.
           -- La pharmacie test a une demande sans saison : les témoins ne lui ressemblent pas, on ne corrige pas.
           CASE WHEN pharmacies.est_pharmacie_test THEN 1.0
                WHEN ventes_temoins.temoins_avant >= 5 AND ventes_temoins.temoins_pendant >= 5
                THEN (ventes_temoins.temoins_pendant / jours_ouverts.jours_pendant)
                   / (ventes_temoins.temoins_avant / jours_ouverts.jours_avant)
                ELSE 1.0 END AS evolution_temoins
    FROM diffusions_comparables AS diffusions
    JOIN jours_ouverts    USING (code_diffusion)
    JOIN ventes_pharmacie USING (code_diffusion)
    LEFT JOIN ventes_temoins USING (code_produit, date_debut, date_fin)
    JOIN dim_pharmacie AS pharmacies ON pharmacies.code_pharmacie = diffusions.code_pharmacie
    WHERE jours_ouverts.jours_avant > 0 AND jours_ouverts.jours_pendant > 0
)
SELECT code_diffusion, code_pharmacie, code_produit, type_emplacement, exposition, code_campagne, date_debut, date_fin,
       jours_avant, jours_pendant, ventes_avant, ventes_pendant,
       nombre_pharmacies_temoins, temoins_avant, temoins_pendant,
       ROUND(evolution_temoins, 3) AS evolution_temoins,
       ROUND(ventes_avant / jours_avant * jours_pendant * evolution_temoins, 2) AS ventes_attendues_sans_mise_en_avant,
       ROUND(ventes_pendant / NULLIF(ventes_avant / jours_avant * jours_pendant * evolution_temoins, 0), 3) AS effet_estime
FROM calcul;

-- Synthèse par exposition et catégorie.
-- L'effet moyen est un rapport de sommes : les gros vendeurs pèsent plus que les petits.
CREATE OR REPLACE TABLE analyse_effet_mises_en_avant_synthese AS
SELECT effets.exposition,
       COALESCE(produits.categorie, 'Toutes catégories')                     AS categorie,
       COUNT(*)                                                             AS nombre_diffusions,
       SUM(effets.ventes_pendant)                                           AS ventes_pendant,
       ROUND(SUM(effets.ventes_attendues_sans_mise_en_avant), 1)            AS ventes_attendues_sans_mise_en_avant,
       ROUND(SUM(effets.ventes_pendant) - SUM(effets.ventes_attendues_sans_mise_en_avant), 1) AS ventes_supplementaires,
       ROUND(SUM(effets.ventes_pendant) / NULLIF(SUM(effets.ventes_attendues_sans_mise_en_avant), 0), 3) AS effet_moyen
FROM analyse_effet_mises_en_avant AS effets
JOIN dim_produit   AS produits   ON produits.code_produit = effets.code_produit
JOIN dim_pharmacie AS pharmacies ON pharmacies.code_pharmacie = effets.code_pharmacie
WHERE NOT pharmacies.est_pharmacie_test
GROUP BY GROUPING SETS ((effets.exposition, produits.categorie), (effets.exposition));
