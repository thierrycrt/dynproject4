"""Tests du tableau de bord, sans navigateur (outil de test de Streamlit)."""
from __future__ import annotations

import shutil
import threading

import duckdb
import pytest
from streamlit.testing.v1 import AppTest

from conftest import DOSSIER_PHASE3
from pages_html import calculs

FICHIER_TABLEAU = str(DOSSIER_PHASE3 / "tableau_de_bord.py")


@pytest.fixture
def application(chaine, monkeypatch):
    monkeypatch.setenv("DYNPROJECT_BASE", str(chaine["base"]))
    application_test = AppTest.from_file(FICHIER_TABLEAU, default_timeout=60)
    application_test.run()
    return application_test


ONGLETS = ["Vue d'ensemble", "Produits", "Moyenne des ventes produit", "Têtes de gondole", "Ventes TG",
           "Ventes TG globales", "Achats et stock", "Risque de rupture", "Prévision des ventes", "Qualité des données"]


def test_tous_les_onglets_s_affichent_sans_erreur(application):
    assert not application.exception
    assert [onglet.label for onglet in application.tabs] == ONGLETS
    libelles = [indicateur.label for indicateur in application.metric]
    assert "Chiffre d'affaires TTC" in libelles and "Tête de gondole" in libelles and "Lignes lues" in libelles
    # Onglets repris de la V2 : moyenne produit, ventes TG, TG globales, risque de rupture.
    for libelle in ("Écart vs référence", "Occupation", "CA additionnel", "Rupture probable à 15 jours"):
        assert libelle in libelles
    assert "Déjà en rupture" not in libelles      # les produits déjà en rupture ne sont pas affichés
    # Le petit jeu (1 an) n'a pas de prévision : l'onglet le dit, sans erreur.
    assert any("86 semaines" in message.value for message in application.info)


def test_analyses_sur_deux_ans(chemin_base_deux_ans, monkeypatch):
    """Sur 2 ans, l'onglet prévision affiche les 4 semaines prévues et la qualité du modèle."""
    monkeypatch.setenv("DYNPROJECT_BASE", str(chemin_base_deux_ans))
    application_test = AppTest.from_file(FICHIER_TABLEAU, default_timeout=120)
    application_test.run()
    assert not application_test.exception
    libelles = [indicateur.label for indicateur in application_test.metric]
    assert sum(libelle.startswith("S+") for libelle in libelles) == 4
    assert "Erreur du modèle (WAPE)" in libelles
    assert not any("86 semaines" in message.value for message in application_test.info)


def test_choix_d_un_autre_produit_et_d_un_autre_emplacement(application):
    """Changer de produit ou d'emplacement recalcule l'onglet sans erreur."""
    application.selectbox(key="produit_code").select_index(1).run()
    application.selectbox(key="tg_code").select_index(1).run()
    application.radio(key="rupture_horizon").set_value(60).run()
    application.radio(key="parc_periode").set_value("3 derniers mois").run()
    assert not application.exception


def test_pharmacies_test_cachees_par_defaut(chaine, tmp_path, monkeypatch):
    """PH0000 et PH9999 n'apparaissent dans le filtre que si on coche la case."""
    base = tmp_path / "deux_pharmacies_test.duckdb"
    shutil.copy(chaine["base"], base)
    with duckdb.connect(str(base)) as connexion:
        connexion.execute("""
            INSERT INTO dim_pharmacie BY NAME
            SELECT * REPLACE ('PH9999' AS code_pharmacie) FROM dim_pharmacie WHERE code_pharmacie = 'PH0000'""")
    monkeypatch.setenv("DYNPROJECT_BASE", str(base))
    application_test = AppTest.from_file(FICHIER_TABLEAU, default_timeout=60)
    application_test.run()
    choix_sans_test = " ".join(application_test.sidebar.multiselect[0].options)
    assert "PH0001" in choix_sans_test and "PH0000" not in choix_sans_test and "PH9999" not in choix_sans_test
    application_test.sidebar.checkbox[0].check().run()
    choix_avec_test = " ".join(application_test.sidebar.multiselect[0].options)
    assert "PH0000" in choix_avec_test and "PH9999" in choix_avec_test
    assert not application_test.exception


def test_base_absente(tmp_path, monkeypatch):
    monkeypatch.setenv("DYNPROJECT_BASE", str(tmp_path / "absente.duckdb"))
    application_test = AppTest.from_file(FICHIER_TABLEAU, default_timeout=30)
    application_test.run()
    assert "Base introuvable" in application_test.error[0].value


def test_noms_des_pharmacies_en_une_requete(chaine):
    """Les noms lus en une fois sont les mêmes que ceux lus un par un."""
    with duckdb.connect(str(chaine["base"]), read_only=True) as connexion:
        noms = calculs.noms_des_pharmacies(connexion)
        assert len(noms) == 4
        assert noms == {code: calculs.nom_de_la_pharmacie(connexion, code) for code in noms}


@pytest.fixture
def base_deux_mille_pharmacies(chaine, tmp_path):
    """La base d'essai, avec 2 000 pharmacies de plus, qui ont chacune un mois de ventes."""
    base = tmp_path / "deux_mille.duckdb"
    shutil.copy(chaine["base"], base)
    with duckdb.connect(str(base)) as connexion:
        connexion.execute("""
            INSERT INTO dim_pharmacie BY NAME
            SELECT * EXCLUDE (numero) REPLACE ('PH' || CAST(1000 + numero AS VARCHAR) AS code_pharmacie)
            FROM (SELECT * FROM dim_pharmacie WHERE code_pharmacie = 'PH0001'), range(2000) AS serie(numero)""")
        connexion.execute("""
            INSERT INTO analyse_tickets_mensuels BY NAME
            SELECT * EXCLUDE (numero) REPLACE ('PH' || CAST(1000 + numero AS VARCHAR) AS code_pharmacie)
            FROM (SELECT * FROM analyse_tickets_mensuels WHERE code_pharmacie = 'PH0001' ORDER BY mois LIMIT 1),
                 range(2000) AS serie(numero)""")
    return base


def test_deux_mille_pharmacies(base_deux_mille_pharmacies, monkeypatch):
    """Le nombre de requêtes ne dépend pas du nombre de pharmacies, et le graphique reste lisible."""
    monkeypatch.setenv("DYNPROJECT_BASE", str(base_deux_mille_pharmacies))
    requetes_de_noms = []
    nom_d_origine = calculs.nom_de_la_pharmacie
    monkeypatch.setattr(calculs, "nom_de_la_pharmacie",
                        lambda connexion, code: requetes_de_noms.append(code) or nom_d_origine(connexion, code))
    application_test = AppTest.from_file(FICHIER_TABLEAU, default_timeout=120)
    application_test.run()
    assert not application_test.exception
    assert len(application_test.selectbox(key="produit_pharmacie").options) == 2003
    assert requetes_de_noms == []
    assert any("Les 30 premières pharmacies sur 2 003" in texte.value for texte in application_test.caption)


def test_peu_de_pharmacies_toutes_dans_le_graphique(application):
    assert not any("premières pharmacies sur" in texte.value for texte in application.caption)


def test_plusieurs_affichages_en_meme_temps(application, chaine):
    """Quatre écrans ouverts en même temps : aucune erreur, et les mêmes chiffres partout."""
    attendu = [(indicateur.label, indicateur.value) for indicateur in application.metric]
    erreurs, ecarts = [], []

    def ouvrir_un_ecran():
        ecran = AppTest.from_file(FICHIER_TABLEAU, default_timeout=120)
        for _ in range(3):
            ecran.run()
            erreurs.extend(erreur.value for erreur in ecran.exception)
            if [(indicateur.label, indicateur.value) for indicateur in ecran.metric] != attendu:
                ecarts.append("chiffres différents")

    ecrans = [threading.Thread(target=ouvrir_un_ecran) for _ in range(4)]
    for ecran in ecrans:
        ecran.start()
    for ecran in ecrans:
        ecran.join()
    assert erreurs == [] and ecarts == []
