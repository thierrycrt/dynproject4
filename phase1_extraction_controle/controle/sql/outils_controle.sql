-- =============================================================================
-- Outils SQL de la phase 1 : corrections et formats attendus.
-- Chaque outil est une petite fonction (MACRO) avec un nom lisible.
-- Toutes les valeurs sont du texte : rien n'est transformé en silence.
-- =============================================================================

-- ---------------------------------------------------------------- corrections

-- Enlève les espaces au début et à la fin (tabulation, espace insécable... compris).
-- Presque aucune valeur n'a d'espace en trop : le test rapide évite un remplacement inutile.
CREATE OR REPLACE MACRO sans_espaces_autour(valeur) AS
    CASE WHEN regexp_matches(valeur, '^[\s\x{0B}\x{1C}-\x{1F}\x{85}\x{A0}\x{1680}\x{2000}-\x{200A}\x{2028}\x{2029}\x{202F}\x{205F}\x{3000}]|[\s\x{0B}\x{1C}-\x{1F}\x{85}\x{A0}\x{1680}\x{2000}-\x{200A}\x{2028}\x{2029}\x{202F}\x{205F}\x{3000}]$')
         THEN regexp_replace(valeur, '^[\s\x{0B}\x{1C}-\x{1F}\x{85}\x{A0}\x{1680}\x{2000}-\x{200A}\x{2028}\x{2029}\x{202F}\x{205F}\x{3000}]+|[\s\x{0B}\x{1C}-\x{1F}\x{85}\x{A0}\x{1680}\x{2000}-\x{200A}\x{2028}\x{2029}\x{202F}\x{205F}\x{3000}]+$', '', 'g')
         ELSE valeur END;

-- Enlève aussi les espaces doublés au milieu : « Soins   visage » -> « Soins visage ».
CREATE OR REPLACE MACRO sans_espaces_en_trop(valeur) AS
    regexp_replace(
        sans_espaces_autour(valeur),
        '[\s\x{0B}\x{1C}-\x{1F}\x{85}\x{A0}\x{1680}\x{2000}-\x{200A}\x{2028}\x{2029}\x{202F}\x{205F}\x{3000}]+',
        ' ', 'g');

-- Remplace le point décimal par une virgule : « 12.5 » -> « 12,5 ».
CREATE OR REPLACE MACRO avec_virgule_decimale(valeur) AS
    CASE WHEN regexp_full_match(valeur, '-?\d+\.\d+') THEN replace(valeur, '.', ',') ELSE valeur END;

-- Forme simplifiée pour comparer deux textes : minuscules, sans accents, espaces uniques.
CREATE OR REPLACE MACRO cle_de_comparaison(valeur) AS
    lower(strip_accents(sans_espaces_en_trop(valeur)));

-- Texte « 12,5 » -> nombre 12.5 (NULL si impossible).
CREATE OR REPLACE MACRO en_nombre(valeur) AS
    TRY_CAST(replace(valeur, ',', '.') AS DOUBLE);

-- ------------------------------------------------- formats attendus, par type

CREATE OR REPLACE MACRO est_au_format_code(valeur)    AS regexp_full_match(valeur, '[A-Z0-9][A-Z0-9_\-]*');
CREATE OR REPLACE MACRO est_au_format_entier(valeur)  AS regexp_full_match(valeur, '-?\d+');
CREATE OR REPLACE MACRO est_au_format_decimal(valeur) AS regexp_full_match(valeur, '-?\d+(,\d+)?');
CREATE OR REPLACE MACRO est_au_format_heure(valeur)   AS regexp_full_match(valeur, '([01]\d|2[0-3]):[0-5]\d');
CREATE OR REPLACE MACRO est_au_format_booleen(valeur) AS valeur IN ('True', 'False');
CREATE OR REPLACE MACRO est_au_format_ean(valeur)     AS regexp_full_match(valeur, '\d{13}');
-- Le format ne suffit pas : 2025-02-30 n'existe pas.
CREATE OR REPLACE MACRO est_au_format_date(valeur) AS
    regexp_full_match(valeur, '\d{4}-\d{2}-\d{2}') AND TRY_CAST(valeur AS DATE) IS NOT NULL;

-- ------------------------------------------------------------------- code EAN

-- Chiffre du code EAN à une position donnée (1 à 13).
CREATE OR REPLACE MACRO chiffre_ean(code_ean, position_chiffre) AS
    TRY_CAST(substr(code_ean, position_chiffre, 1) AS INTEGER);

-- Clé de contrôle EAN-13 : les chiffres de rang pair comptent 3 fois, le total doit être un multiple de 10.
CREATE OR REPLACE MACRO cle_ean13_juste(code_ean) AS
    est_au_format_ean(code_ean)
    AND (    chiffre_ean(code_ean, 1) + chiffre_ean(code_ean, 3) + chiffre_ean(code_ean, 5) + chiffre_ean(code_ean, 7)
           + chiffre_ean(code_ean, 9) + chiffre_ean(code_ean, 11) + chiffre_ean(code_ean, 13)
         + 3 * (chiffre_ean(code_ean, 2) + chiffre_ean(code_ean, 4) + chiffre_ean(code_ean, 6)
              + chiffre_ean(code_ean, 8) + chiffre_ean(code_ean, 10) + chiffre_ean(code_ean, 12))
        ) % 10 = 0;
