"""Tests du chargement et des requêtes du tableau de bord."""
from __future__ import annotations

import json
import shutil

import duckdb
import pytest

from affichage import requetes
from affichage.requetes import Filtres
from chargement.chargement import charger_base
from conftest import sans_message


@pytest.fixture(scope="module")
def connexion(chaine):
    connexion_lecture = duckdb.connect(str(chaine["base"]), read_only=True)
    yield connexion_lecture
    connexion_lecture.close()


def tous_les_filtres(connexion) -> Filtres:
    pharmacies = tuple(requetes.liste_pharmacies(connexion)["code_pharmacie"])
    mois = requetes.liste_mois(connexion)
    return Filtres(pharmacies=pharmacies, mois_debut=mois[0], mois_fin=mois[-1])


# --- Chargement -------------------------------------------------------------------
def test_toutes_les_tables_chargees(chaine, connexion):
    manifeste = json.loads((chaine["entrepot"] / "manifeste.json").read_text(encoding="utf-8"))
    for nom_table, nombre_attendu in manifeste["tables"].items():
        assert connexion.sql(f"SELECT COUNT(*) FROM {nom_table}").fetchall()[0][0] == nombre_attendu
    tables = requetes.tables_disponibles(connexion)
    assert {"qualite_par_table", "qualite_par_regle", "informations_chargement"} <= tables


def test_pas_de_fichier_temporaire_restant(chaine):
    assert not chaine["base"].with_name(chaine["base"].name + ".en_cours").exists()


def test_echec_laisse_l_ancienne_base_intacte(chaine, tmp_path):
    """Si le chargement échoue, la base existante n'est pas touchée."""
    base = tmp_path / "base.duckdb"
    shutil.copy(chaine["base"], base)
    contenu_avant = base.read_bytes()
    entrepot_abime = tmp_path / "entrepot"
    shutil.copytree(chaine["entrepot"], entrepot_abime)
    manifeste = json.loads((entrepot_abime / "manifeste.json").read_text(encoding="utf-8"))
    manifeste["tables"]["dim_produit"] += 1          # on annonce une ligne de trop
    (entrepot_abime / "manifeste.json").write_text(json.dumps(manifeste), encoding="utf-8")
    with pytest.raises(ValueError, match="dim_produit"):
        charger_base(entrepot_abime, None, base, afficher=sans_message)
    assert base.read_bytes() == contenu_avant
    # La base incomplète est effacée : sur un gros jeu, elle occuperait des dizaines de Go.
    assert [fichier.name for fichier in tmp_path.glob("base.duckdb*")] == ["base.duckdb"]


def test_memoire_du_chargement_limitee(chaine, tmp_path):
    """Avec 1 Go au maximum, la base contient les mêmes lignes."""
    base = tmp_path / "base.duckdb"
    charger_base(chaine["entrepot"], chaine["controle"], base, afficher=sans_message, memoire_max_go=1)
    requete = "SELECT * FROM fait_ventes_jour ORDER BY ALL"
    with duckdb.connect(str(base), read_only=True) as limitee, \
            duckdb.connect(str(chaine["base"]), read_only=True) as habituelle:
        assert limitee.execute(requete).fetchall() == habituelle.execute(requete).fetchall()


# --- Requêtes ---------------------------------------------------------------------
def test_indicateurs_coherents_avec_l_entrepot(connexion):
    indicateurs = requetes.indicateurs(connexion, tous_les_filtres(connexion))
    total = connexion.sql("SELECT SUM(montant_ttc) FROM fait_lignes_ventes").fetchall()[0][0]
    assert indicateurs["chiffre_affaires_ttc"] == pytest.approx(total, rel=1e-6)
    assert 10 < indicateurs["panier_moyen_ttc"] < 80
    assert 0.2 < indicateurs["taux_de_marge"] < 0.6


def test_filtre_pharmacie_et_periode(connexion):
    tous = tous_les_filtres(connexion)
    une_pharmacie = Filtres(pharmacies=(tous.pharmacies[1],), mois_debut=tous.mois_debut, mois_fin=tous.mois_fin)
    un_mois = Filtres(pharmacies=tous.pharmacies, mois_debut=tous.mois_debut, mois_fin=tous.mois_debut)
    total = requetes.indicateurs(connexion, tous)["chiffre_affaires_ttc"]
    assert 0 < requetes.indicateurs(connexion, une_pharmacie)["chiffre_affaires_ttc"] < total
    assert len(requetes.chiffre_affaires_par_mois(connexion, un_mois)) == 1


def test_valeur_piegee_sans_effet(connexion):
    """Une valeur de filtre qui ressemble à du SQL est traitée comme un simple texte."""
    tous = tous_les_filtres(connexion)
    piege = Filtres(pharmacies=("PH0001' OR 1=1 --",), mois_debut=tous.mois_debut, mois_fin=tous.mois_fin)
    assert requetes.indicateurs(connexion, piege)["chiffre_affaires_ttc"] is None
    assert requetes.repartition_abc(connexion, "x'; DROP TABLE dim_produit; --").is_empty()
    assert connexion.sql("SELECT COUNT(*) FROM dim_produit").fetchall()[0][0] > 0


def test_requetes_des_onglets(connexion):
    filtres = tous_les_filtres(connexion)
    assert set(requetes.repartition_abc(connexion, filtres.pharmacies[1])["classe_abc"]) == {"A", "B", "C"}
    assert len(requetes.meilleurs_produits(connexion, filtres.pharmacies[1], 5)) == 5
    assert set(requetes.effet_par_exposition(connexion)["exposition"]) >= {"TETE_DE_GONDOLE"}
    assert not requetes.saisonnalite(connexion).is_empty()
    assert not requetes.unites_gratuites(connexion).is_empty()
    assert not requetes.stock_par_mois(connexion, filtres).is_empty()
    assert requetes.qualite_par_table(connexion)["lignes_rejetees"].sum() > 0
