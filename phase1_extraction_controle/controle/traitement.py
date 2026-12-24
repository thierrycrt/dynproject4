"""Contrôle d'une table avec DuckDB : lecture, corrections, règles, doublons et références.

Chaque ligne reçoit un statut :
  PROPRE : la ligne passe tous les contrôles (éventuellement après correction) ;
  ISOLE  : la ligne est juste mais à traiter à part (retour client) ;
  REJETE : la ligne est fausse, elle part en quarantaine avec la règle qui l'a arrêtée.
La première règle qui arrête une ligne est la seule retenue.

Pour tenir en mémoire, chaque fichier mensuel est traité seul puis rangé en Parquet dans en_cours/.
La vue suivi_<table> rassemble tous les mois et ajoute les arrêts décidés plus tard (table arrets).
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path

import duckdb

from .base_de_travail import chemin_sql, nom_sql, texte_sql
from .regles import PROPRE, REJETE, liste_des_regles_sql, numero_de_la_regle_sql, regles_sur_une_ligne
from .schemas import Table

FORMAT_MOIS_DU_FICHIER = re.compile(r"_(\d{4}-\d{2})\.csv$")


@dataclass(frozen=True)
class FichierSource:
    """Un fichier CSV de la source, et le mois inscrit dans son nom (vide s'il n'y en a pas)."""
    chemin: Path
    nom_relatif: str        # exemple : ventes/tickets_2025-01.csv
    mois: str               # exemple : 2025-01


class ControleTable:
    """Contrôle une table du début à la fin. Les autres tables sont lues par leurs vues suivi_<table>."""

    def __init__(self, connexion: duckdb.DuckDBPyConnection, table: Table, ordre_table: int, dossier_source: Path,
                 dossier_en_cours: Path) -> None:
        self.connexion = connexion
        self.table = table
        self.ordre_table = ordre_table
        self.dossier_source = dossier_source
        self.dossier_lignes = dossier_en_cours / table.nom
        self.vue = f"suivi_{table.nom}"
        self.colonnes = list(table.colonnes)
        self.fichiers = lister_fichiers(dossier_source, table)

    # -----------------------------------------------------------------------
    # Étape 1 : lecture, corrections et règles sur une ligne, fichier par fichier
    # -----------------------------------------------------------------------
    def lire_et_controler_les_lignes(self, date_extraction: dt.date) -> None:
        self.dossier_lignes.mkdir(parents=True)
        for fichier in self.fichiers:
            self._lire_fichier(fichier)
            self._preparer_ecritures_de_reference()
            self._ranger_lignes_controlees(fichier, date_extraction)
            self._noter_corrections(fichier)
        self.connexion.execute("DROP TABLE lecture_du_fichier")
        self._creer_vue_de_suivi()

    def _lire_fichier(self, fichier: FichierSource) -> None:
        """Lit un fichier comme du texte : aucune valeur n'est transformée à la lecture."""
        colonnes_fichier = lire_entete(fichier.chemin)
        colonnes_manquantes = set(self.colonnes) - set(colonnes_fichier)
        if colonnes_manquantes:
            raise ValueError(f"{fichier.chemin.name} : colonnes manquantes {sorted(colonnes_manquantes)}")
        types_sql = ", ".join(f"{texte_sql(colonne)}: 'VARCHAR'" for colonne in colonnes_fichier)
        toutes_les_valeurs = ", ".join(f"COALESCE({nom_sql(colonne)}, '')" for colonne in colonnes_fichier)
        # Les gros fichiers mensuels sont lus par plusieurs cœurs à la fois.
        lecture_parallele = "true" if fichier.mois else "false"
        # Texte complet gardé seulement si le fichier n'a pas exactement les colonnes attendues.
        texte_complet = "NULL" if colonnes_fichier == self.colonnes else f"concat_ws(';', {toutes_les_valeurs})"
        self.connexion.execute(f"""
            CREATE OR REPLACE TEMP TABLE lecture_du_fichier AS
            SELECT {", ".join(f"COALESCE({colonne}, '') AS {colonne}" for colonne in self.colonnes)},
                   CAST({texte_complet} AS VARCHAR) AS texte_complet
            FROM read_csv({chemin_sql(fichier.chemin)}, delim = ';', quote = '"', escape = '"', header = true,
                          auto_detect = false, null_padding = true, parallel = {lecture_parallele},
                          columns = {{{types_sql}}})""")

    def _preparer_ecritures_de_reference(self) -> None:
        """Pour chaque texte à unifier, l'écriture la plus fréquente (à égalité, la première du fichier).

        Exemple : « Soins visage » (900 fois) et « SOINS VISAGE » (2 fois) -> « Soins visage ».
        """
        for colonne in self.table.textes_a_unifier:
            self.connexion.execute(f"""
                CREATE OR REPLACE TEMP TABLE ecriture_{colonne} AS
                WITH ecritures AS (
                    SELECT sans_espaces_en_trop({colonne}) AS ecriture,
                           COUNT(*)                        AS nombre_lignes,
                           MIN(rowid)                      AS premiere_ligne
                    FROM lecture_du_fichier
                    GROUP BY ecriture
                )
                SELECT cle_de_comparaison(ecriture) AS cle_ecriture,
                       FIRST(ecriture ORDER BY nombre_lignes DESC, premiere_ligne) AS ecriture_de_reference
                FROM ecritures
                WHERE ecriture <> ''
                GROUP BY cle_ecriture""")

    def _valeurs_par_etape_sql(self) -> str:
        """Requête qui garde, pour chaque colonne, la valeur à chaque étape de correction.

        <colonne>_lue -> <colonne>_sans_espaces -> <colonne>_bien_ecrite -> <colonne> (valeur finale).
        """
        lues, sans_espaces, bien_ecrites, finales, jointures = [], [], [], [], []
        for colonne, type_colonne in self.table.colonnes.items():
            outil_espaces = "sans_espaces_en_trop" if type_colonne == "texte" else "sans_espaces_autour"
            outil_ecriture = {"code": "upper", "decimal": "avec_virgule_decimale"}.get(type_colonne, "")
            lues.append(f"{colonne} AS {colonne}_lue")
            sans_espaces.append(f"{outil_espaces}({colonne}_lue) AS {colonne}_sans_espaces")
            bien_ecrites.append(f"{outil_ecriture}({colonne}_sans_espaces) AS {colonne}_bien_ecrite")
            if colonne in self.table.textes_a_unifier:
                finales.append(f"COALESCE(ecriture_{colonne}.ecriture_de_reference, {colonne}_bien_ecrite) AS {colonne}")
                jointures.append(f"LEFT JOIN ecriture_{colonne}"
                                 f" ON ecriture_{colonne}.cle_ecriture = cle_de_comparaison({colonne}_bien_ecrite)")
            else:
                finales.append(f"{colonne}_bien_ecrite AS {colonne}")
        separateur = ",\n                   "
        return f"""
            WITH valeurs_lues AS (
                SELECT rowid + 2 AS numero_ligne_source,   -- la ligne 1 du fichier est l'en-tête
                   texte_complet,
                   {separateur.join(lues)}
                FROM lecture_du_fichier
            ), valeurs_sans_espaces AS (
                SELECT *,
                   {separateur.join(sans_espaces)}
                FROM valeurs_lues
            ), valeurs_bien_ecrites AS (
                SELECT *,
                   {separateur.join(bien_ecrites)}
                FROM valeurs_sans_espaces
            ), valeurs_finales AS (
                SELECT valeurs_bien_ecrites.*,
                   {separateur.join(finales)}
                FROM valeurs_bien_ecrites
                {" ".join(jointures)}
            )"""

    def _etapes_de_correction(self) -> list[tuple[str, str, str, str]]:
        """Liste des corrections possibles : (colonne, valeur avant, valeur après, règle), dans l'ordre."""
        etapes = []
        for colonne, type_colonne in self.table.colonnes.items():
            etapes.append((colonne, f"{colonne}_lue", f"{colonne}_sans_espaces", "ESPACES_EN_TROP"))
            if type_colonne == "code":
                etapes.append((colonne, f"{colonne}_sans_espaces", f"{colonne}_bien_ecrite", "CODE_EN_MINUSCULES"))
            if type_colonne == "decimal":
                etapes.append((colonne, f"{colonne}_sans_espaces", f"{colonne}_bien_ecrite", "POINT_DECIMAL"))
        for colonne in self.table.textes_a_unifier:
            etapes.append((colonne, f"{colonne}_bien_ecrite", colonne, "ECRITURE_UNIFIEE"))
        return etapes

    def _ligne_source_sql(self) -> str:
        """Texte exact de la ligne, tel qu'il était dans le fichier."""
        valeurs_lues = ", ".join(f"{colonne}_lue" for colonne in self.colonnes)
        return f"COALESCE(texte_complet, concat_ws(';', {valeurs_lues}))"

    def _ranger_lignes_controlees(self, fichier: FichierSource, date_extraction: dt.date) -> None:
        """Corrige les lignes, applique les règles, puis range le résultat en Parquet."""
        regles = regles_sur_une_ligne(self.table, date_extraction, fichier.mois)
        nombre_corrections = " + ".join(f"CAST({avant} <> {apres} AS INTEGER)"
                                        for _, avant, apres, _ in self._etapes_de_correction())
        chemin_parquet = self.dossier_lignes / f"{fichier.chemin.stem}.parquet"
        self.connexion.execute(f"""
            COPY (
            {self._valeurs_par_etape_sql()},
            lignes_controlees AS (
                SELECT *,
                       {nombre_corrections} AS nombre_corrections,
                       {numero_de_la_regle_sql(regles)} AS numero_regle
                FROM valeurs_finales
            ), regles(numero_regle, statut, regle, detail) AS (
               {liste_des_regles_sql(regles)}
            )
            SELECT {", ".join(self.colonnes)},
                   {texte_sql(fichier.nom_relatif)} AS fichier_source,
                   {texte_sql(fichier.mois)}        AS mois,
                   numero_ligne_source, nombre_corrections, statut, regle, detail,
                   -- Texte d'origine : seulement si la ligne est corrigée ou arrêtée (ou si le fichier a d'autres colonnes).
                   CASE WHEN nombre_corrections > 0 OR numero_regle > 0 OR texte_complet IS NOT NULL
                        THEN {self._ligne_source_sql()} END AS ligne_source
            FROM lignes_controlees
            JOIN regles USING (numero_regle)
            ) TO {chemin_sql(chemin_parquet)} (FORMAT PARQUET)""")

    def _noter_corrections(self, fichier: FichierSource) -> None:
        """Note chaque valeur corrigée : avant, après, règle."""
        chemin_parquet = self.dossier_lignes / f"{fichier.chemin.stem}.parquet"
        if self._compter(f"read_parquet({chemin_sql(chemin_parquet)}) WHERE nombre_corrections > 0") == 0:
            return
        etapes = self._etapes_de_correction()
        une_valeur_a_change = " OR ".join(f"{avant} <> {apres}" for _, avant, apres, _ in etapes)
        # Peu de lignes sont corrigées : on les met de côté avant de regarder colonne par colonne.
        self.connexion.execute(f"""
            CREATE OR REPLACE TEMP TABLE lignes_corrigees AS
            {self._valeurs_par_etape_sql()}
            SELECT * FROM valeurs_finales WHERE {une_valeur_a_change}""")
        for ordre_correction, (colonne, avant, apres, regle) in enumerate(etapes):
            self.connexion.execute(f"""
                INSERT INTO corrections
                SELECT {self.ordre_table}, {ordre_correction}, {texte_sql(self.table.nom)},
                       {texte_sql(fichier.nom_relatif)}, numero_ligne_source,
                       {texte_sql(colonne)}, {avant}, {apres}, {texte_sql(regle)}, {self._ligne_source_sql()}
                FROM lignes_corrigees
                WHERE {avant} <> {apres}""")

    def _creer_vue_de_suivi(self) -> None:
        """Vue de toutes les lignes de la table, avec leur statut à jour."""
        self.connexion.execute(f"""
            CREATE VIEW {self.vue} AS
            SELECT lignes.* REPLACE (
                       COALESCE(arrets.statut, lignes.statut) AS statut,
                       COALESCE(arrets.regle, lignes.regle)   AS regle,
                       COALESCE(arrets.detail, lignes.detail) AS detail)
            FROM read_parquet({chemin_sql(self.dossier_lignes / "*.parquet")}) AS lignes
            LEFT JOIN arrets
                   ON arrets.nom_table = {texte_sql(self.table.nom)}
                  AND arrets.fichier_source = lignes.fichier_source
                  AND arrets.numero_ligne_source = lignes.numero_ligne_source""")

    # -----------------------------------------------------------------------
    # Étape 2 : doublons
    # -----------------------------------------------------------------------
    def controler_doublons(self) -> None:
        """Doublons exacts, puis doublons de clé, dans chaque fichier puis entre les mois.

        À clé égale, on garde : la ligne sans correction, puis (tickets) la plus tôt dans la journée,
        puis la première du fichier.
        """
        for fichier in self.fichiers:
            self._rejeter_doublons_du_fichier(fichier)
        # Si la clé contient la date du mois, deux mois ne peuvent pas avoir la même clé.
        cle_sur_plusieurs_mois = self.table.cle and self.table.date_du_fichier_mensuel not in self.table.cle
        if len(self.fichiers) > 1 and cle_sur_plusieurs_mois:
            self._rejeter_doublons_entre_les_mois()

    def _ordre_de_preference_sql(self) -> str:
        """À clé égale, la première ligne dans cet ordre est gardée."""
        heure = "heure_vente, " if self.table.nom == "tickets" else ""
        return f"nombre_corrections, {heure}fichier_source, numero_ligne_source"

    def _ajouter_arrets(self, regle: str, detail: str, lignes_a_rejeter_sql: str) -> None:
        """Rejette les lignes données par une requête (fichier_source, numero_ligne_source)."""
        self.connexion.execute(f"""
            INSERT INTO arrets
            SELECT {texte_sql(self.table.nom)}, fichier_source, numero_ligne_source,
                   {texte_sql(REJETE)}, {texte_sql(regle)}, {texte_sql(detail)}
            FROM ({lignes_a_rejeter_sql}) AS lignes_a_rejeter""")

    def _rejeter_doublons_de_cle(self, condition_candidates_sql: str) -> None:
        cle = ", ".join(self.table.cle)
        self._ajouter_arrets("DOUBLON_CLE", "même " + " + ".join(self.table.cle) + " qu'une autre ligne", f"""
            SELECT fichier_source, numero_ligne_source
            FROM {self.vue}
            WHERE statut = {texte_sql(PROPRE)} AND {condition_candidates_sql}
            QUALIFY ROW_NUMBER() OVER (PARTITION BY {cle} ORDER BY {self._ordre_de_preference_sql()}) > 1""")

    def _rejeter_doublons_du_fichier(self, fichier: FichierSource) -> None:
        """Deux lignes identiques ont la même date, donc le même fichier : un fichier à la fois suffit."""
        colonnes_a_comparer = ", ".join(self.table.cle or self.colonnes)
        # Premier tri rapide : les empreintes vues plusieurs fois. Le contrôle exact ne porte que sur elles.
        self.connexion.execute(f"""
            CREATE OR REPLACE TEMP TABLE empreintes_repetees AS
            SELECT hash({colonnes_a_comparer}) AS empreinte
            FROM {self.vue}
            WHERE fichier_source = {texte_sql(fichier.nom_relatif)} AND statut = {texte_sql(PROPRE)}
            GROUP BY empreinte
            HAVING COUNT(*) > 1""")
        if self._compter("empreintes_repetees") == 0:
            return
        candidates = (f"fichier_source = {texte_sql(fichier.nom_relatif)}"
                      f" AND hash({colonnes_a_comparer}) IN (SELECT empreinte FROM empreintes_repetees)")
        self._ajouter_arrets("DOUBLON_EXACT", "ligne identique déjà présente", f"""
            SELECT fichier_source, numero_ligne_source
            FROM {self.vue}
            WHERE statut = {texte_sql(PROPRE)} AND {candidates}
            QUALIFY ROW_NUMBER() OVER (PARTITION BY {", ".join(self.colonnes)} ORDER BY numero_ligne_source) > 1""")
        if self.table.cle:
            self._rejeter_doublons_de_cle(candidates)

    def _rejeter_doublons_entre_les_mois(self) -> None:
        """Même clé dans deux mois différents."""
        premiere_colonne = self.table.cle[0]
        # Premier tri rapide : les codes vus dans plusieurs mois. Le contrôle exact ne porte que sur eux.
        self.connexion.execute(f"""
            CREATE OR REPLACE TEMP TABLE empreintes_sur_plusieurs_mois AS
            SELECT hash({premiere_colonne}) AS empreinte
            FROM {self.vue}
            WHERE statut = {texte_sql(PROPRE)}
            GROUP BY empreinte
            HAVING MIN(mois) <> MAX(mois)""")
        if self._compter("empreintes_sur_plusieurs_mois") > 0:
            self._rejeter_doublons_de_cle(
                f"hash({premiere_colonne}) IN (SELECT empreinte FROM empreintes_sur_plusieurs_mois)")

    def controler_ean_en_double(self) -> None:
        """Même code EAN sous deux codes produits : on garde celui que les pharmacies utilisent."""
        chemin_assortiment = self.dossier_source / "referentiels" / "assortiment.csv"
        types_sql = ", ".join(f"{texte_sql(colonne)}: 'VARCHAR'" for colonne in lire_entete(chemin_assortiment))
        self.connexion.execute(f"""
            CREATE OR REPLACE TEMP TABLE produits_utilises AS
            SELECT DISTINCT upper(sans_espaces_autour(code_produit)) AS code_produit
            FROM read_csv({chemin_sql(chemin_assortiment)}, delim = ';', quote = '"', escape = '"', header = true,
                          auto_detect = false, null_padding = true, parallel = false, columns = {{{types_sql}}})""")
        self._ajouter_arrets("EAN_EN_DOUBLE", "code EAN déjà utilisé par un autre produit", f"""
            SELECT produits.fichier_source, produits.numero_ligne_source
            FROM {self.vue} AS produits
            LEFT JOIN produits_utilises USING (code_produit)
            WHERE produits.statut = {texte_sql(PROPRE)}
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY produits.code_ean13
                ORDER BY produits_utilises.code_produit IS NULL, produits.nombre_corrections,
                         produits.numero_ligne_source) > 1""")

    # -----------------------------------------------------------------------
    # Étape 3 : références vers d'autres tables
    # -----------------------------------------------------------------------
    def controler_references(self, controles: dict[str, "ControleTable"]) -> None:
        for reference in self.table.references:
            self.rejeter_si_absent(controles[reference.table_cible], reference.colonnes, reference.colonnes_cible,
                                   "REFERENCE_INCONNUE",
                                   " + ".join(reference.colonnes) + f" absent de {reference.table_cible}")

    def rejeter_si_absent(self, cible: "ControleTable", colonnes: tuple[str, ...], colonnes_cible: tuple[str, ...],
                          regle: str, detail: str) -> None:
        """Rejette les lignes dont le code n'existe pas dans les lignes gardées de la table cible."""
        meme_code = " AND ".join(f"cible.{colonne_cible} = lignes.{colonne}"
                                 for colonne, colonne_cible in zip(colonnes, colonnes_cible))

        colonnes_du_code = ", ".join(f"lignes.{colonne}" for colonne in colonnes)

        def absentes_sql(source: str, mois: str | None = None) -> str:
            """Lignes de la source dont le code est absent de la cible (dans un mois donné, ou dans tous)."""
            filtre_lignes = f"AND lignes.mois = {texte_sql(mois)}" if mois else ""
            filtre_cible = f"AND cible.mois = {texte_sql(mois)}" if mois else ""
            return f"""
                SELECT lignes.fichier_source, lignes.numero_ligne_source, {colonnes_du_code}
                FROM {source} AS lignes
                WHERE lignes.statut = {texte_sql(PROPRE)} {filtre_lignes}
                  AND NOT EXISTS (SELECT 1 FROM {cible.vue} AS cible
                                  WHERE {meme_code} AND cible.statut <> {texte_sql(REJETE)} {filtre_cible})"""

        if not cible.est_mensuelle:
            self._ajouter_arrets(regle, detail, absentes_sql(self.vue))
            return
        # Table cible très grande : on cherche d'abord dans le même mois, ce qui suffit presque toujours.
        # Le reste (commande livrée le mois suivant...) est cherché dans tous les mois.
        self.connexion.execute(f"""
            CREATE OR REPLACE TEMP TABLE a_chercher_dans_tous_les_mois AS
            SELECT *, {texte_sql(PROPRE)} AS statut FROM ({absentes_sql(self.vue)}) AS absentes LIMIT 0""")
        for fichier in self.fichiers:
            self.connexion.execute(f"""
                INSERT INTO a_chercher_dans_tous_les_mois
                SELECT *, {texte_sql(PROPRE)} AS statut FROM ({absentes_sql(self.vue, fichier.mois)}) AS absentes""")
        if self._compter("a_chercher_dans_tous_les_mois") > 0:
            self._ajouter_arrets(regle, detail, absentes_sql("a_chercher_dans_tous_les_mois"))

    # -----------------------------------------------------------------------
    # Étape 4 : règles entre tables
    # -----------------------------------------------------------------------
    def controler_surlivraison(self, lignes_commande: "ControleTable") -> None:
        """Une réception ne peut pas dépasser la quantité commandée, même commandée un autre mois."""
        self.connexion.execute("""
            CREATE OR REPLACE TEMP TABLE receptions_d_un_autre_mois (
                fichier_source VARCHAR, numero_ligne_source BIGINT, code_commande VARCHAR, numero_ligne VARCHAR,
                quantite_recue VARCHAR)""")
        regle, detail = "SURLIVRAISON", "quantité reçue supérieure à la quantité commandée"
        for fichier in self.fichiers:
            # Commandes et réceptions du même mois.
            self.connexion.execute(f"""
                CREATE OR REPLACE TEMP TABLE receptions_du_mois AS
                SELECT receptions.fichier_source, receptions.numero_ligne_source, receptions.code_commande,
                       receptions.numero_ligne, receptions.quantite_recue, commandes.quantite_commandee
                FROM {self.vue} AS receptions
                LEFT JOIN {lignes_commande.vue} AS commandes
                       ON commandes.code_commande = receptions.code_commande
                      AND commandes.numero_ligne = receptions.numero_ligne
                      AND commandes.statut <> {texte_sql(REJETE)}
                      AND commandes.mois = {texte_sql(fichier.mois)}
                WHERE receptions.mois = {texte_sql(fichier.mois)} AND receptions.statut = {texte_sql(PROPRE)}""")
            self._ajouter_arrets(regle, detail, """
                SELECT fichier_source, numero_ligne_source FROM receptions_du_mois
                WHERE en_nombre(quantite_recue) > en_nombre(quantite_commandee)""")
            self.connexion.execute("""
                INSERT INTO receptions_d_un_autre_mois
                SELECT * EXCLUDE (quantite_commandee) FROM receptions_du_mois WHERE quantite_commandee IS NULL""")
        self.connexion.execute("DROP TABLE receptions_du_mois")
        self._ajouter_arrets(regle, detail, f"""
            SELECT receptions.fichier_source, receptions.numero_ligne_source
            FROM receptions_d_un_autre_mois AS receptions
            JOIN {lignes_commande.vue} AS commandes
              ON commandes.code_commande = receptions.code_commande
             AND commandes.numero_ligne = receptions.numero_ligne
             AND commandes.statut <> {texte_sql(REJETE)}
            WHERE en_nombre(receptions.quantite_recue) > en_nombre(commandes.quantite_commandee)""")

    # -----------------------------------------------------------------------
    # Petits outils
    # -----------------------------------------------------------------------
    @property
    def est_mensuelle(self) -> bool:
        return bool(self.table.date_du_fichier_mensuel)

    def _compter(self, source_sql: str) -> int:
        return self.connexion.execute(f"SELECT COUNT(*) FROM {source_sql}").fetchall()[0][0]


def lister_fichiers(dossier_source: Path, table: Table) -> list[FichierSource]:
    """Les fichiers d'une table, dans l'ordre de leur nom. Un seul fichier par mois est accepté."""
    fichiers = []
    for chemin in sorted(dossier_source.glob(table.motif_fichiers)):
        mois_trouve = FORMAT_MOIS_DU_FICHIER.search(chemin.name) if table.date_du_fichier_mensuel else None
        fichiers.append(FichierSource(chemin, chemin.relative_to(dossier_source).as_posix(),
                                      mois_trouve.group(1) if mois_trouve else ""))
    if not fichiers:
        raise FileNotFoundError(f"aucun fichier pour la table {table.nom} ({table.motif_fichiers})")
    mois = [fichier.mois for fichier in fichiers]
    if len(set(mois)) != len(mois):
        raise ValueError(f"table {table.nom} : il faut un seul fichier par mois")
    return fichiers


def lire_entete(chemin: Path) -> list[str]:
    """Noms des colonnes : première ligne du fichier."""
    with open(chemin, encoding="utf-8-sig", newline="") as lecture:
        return next(csv.reader(lecture, delimiter=";"), [])
