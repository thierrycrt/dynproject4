"""Tests des 5 pages HTML reprises de la V2 : chiffres, fichiers produits et sécurité."""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess

import duckdb
import pytest

import page_moyenne_ventes_produit
import page_prevision_ventes
import page_risques_rupture
import page_ventes_tg
import page_ventes_tg_globales
from conftest import DOSSIER_PHASE3, sans_message
from pages_html import calculs, rendu
from pages_html.options import TABLES_PREVISION, ErreurDeChoix, ouvrir_base, verifier_tables

DOSSIER_MODELES = DOSSIER_PHASE3 / "pages_html" / "modeles"


@pytest.fixture(scope="module")
def connexion(chaine):
    connexion_lecture = ouvrir_base(chaine["base"])
    yield connexion_lecture
    connexion_lecture.close()


@pytest.fixture(scope="module")
def pharmacie(connexion) -> str:
    return calculs.pharmacie_par_defaut(connexion)


@pytest.fixture(scope="module")
def base_deux_ans(chemin_base_deux_ans):
    connexion_lecture = ouvrir_base(chemin_base_deux_ans)
    yield connexion_lecture
    connexion_lecture.close()


def donnees_de_la_page(chemin) -> dict:
    """Relit le bloc JSON écrit dans la page."""
    html = chemin.read_text(encoding="utf-8")
    bloc = re.search(r'<script id="donnees" type="application/json">(.*?)</script>', html, flags=re.DOTALL)
    return json.loads(bloc.group(1))


# --- Les 3 pages ------------------------------------------------------------------
def test_page_moyenne_ventes_produit(connexion, pharmacie, tmp_path):
    code_produit = calculs.produit_le_plus_mis_en_avant(connexion, pharmacie)
    [chemin] = page_moyenne_ventes_produit.generer(connexion, pharmacie, [code_produit], 52, tmp_path, afficher=sans_message)
    assert chemin.name == f"moyenne_ventes_{code_produit}_{pharmacie}.html"
    fiche = donnees_de_la_page(chemin)["fiche"]
    assert len(fiche["semaines"]) == 52
    assert fiche["indicateurs"]["nombre_diffusions"] > 0
    # Le total de la page = la somme des ventes de la base sur les mêmes semaines.
    total_base = connexion.execute("""
        SELECT SUM(quantite_vendue) FROM fait_ventes_stock_semaine
        WHERE code_pharmacie = ? AND code_produit = ? AND semaine BETWEEN ? AND ?""",
                                   [pharmacie, code_produit, fiche["debut"], fiche["fin"]]).fetchall()[0][0]
    assert fiche["indicateurs"]["quantite_vendue"] == total_base
    assert sum(mois["quantite_totale"] for mois in fiche["mois"]) == total_base


def test_page_ventes_tg(connexion, pharmacie, tmp_path):
    emplacements = calculs.emplacements_de_la_pharmacie(connexion, pharmacie)
    code_emplacement = emplacements.sort("nombre_diffusions")["code_emplacement"][-1]
    [chemin] = page_ventes_tg.generer(connexion, pharmacie, [code_emplacement], 52, tmp_path, afficher=sans_message)
    donnees = donnees_de_la_page(chemin)
    fiche = donnees["fiche"]
    assert fiche["emplacement"]["code_emplacement"] == code_emplacement
    assert fiche["indicateurs"]["quantite_vendue"] == sum(ligne["quantite_vendue"] for ligne in fiche["par_produit"])
    # Chaque produit a une couleur, les 8 premiers une couleur de la palette.
    assert set(donnees["couleurs"]) == {ligne["code_produit"] for ligne in fiche["par_produit"]}
    assert list(donnees["couleurs"].values())[:8] == rendu.PALETTE[:min(8, len(fiche["par_produit"]))]


def test_page_ventes_tg_globales(connexion, pharmacie, tmp_path):
    chemin = page_ventes_tg_globales.generer(connexion, pharmacie, tmp_path, afficher=sans_message)
    donnees = donnees_de_la_page(chemin)
    assert [periode["nombre_semaines"] for periode in donnees["periodes"]] == [13, 26, 52, 104]
    assert [periode["par_defaut"] for periode in donnees["periodes"]] == [False, False, True, False]
    for periode in donnees["periodes"]:
        performance = periode["performance"]
        # Le CA additionnel global = la somme des mois (chaque gain partagé n'est compté qu'une fois).
        total_des_mois = sum(sum(mois["par_emplacement"].values()) for mois in performance["mensuel"])
        assert total_des_mois == pytest.approx(performance["indicateurs"]["montant_additionnel"], abs=1)


def test_page_risques_rupture(connexion, pharmacie, tmp_path):
    chemins = page_risques_rupture.generer(connexion, pharmacie, tmp_path, avec_csv=True, afficher=sans_message)
    assert [chemin.name for chemin in chemins] == [f"risques_rupture_{pharmacie}.html", f"risques_rupture_{pharmacie}.csv"]
    risques = donnees_de_la_page(chemins[0])["risques"]
    # Tous les produits simulés sont dans la page, et les compteurs correspondent aux niveaux de risque.
    assert len(risques["produits"]) == risques["compteurs"]["produits_simules"]
    for horizon in calculs.HORIZONS_RUPTURE:
        probables = sum(produit[f"risque_{horizon}j"] == "probable" for produit in risques["produits"])
        assert probables == risques["compteurs"][f"rupture_probable_{horizon}j"]
    # Le CSV a une ligne par produit (format Excel français).
    assert len(chemins[1].read_text(encoding="utf-8-sig").splitlines()) == len(risques["produits"]) + 1


def test_selection_de_la_tuile_comme_la_v2():
    produits = [{"code_produit": "A", "proba_rupture_15j": 0.9, "couverture_jours": 8.0},
                {"code_produit": "B", "proba_rupture_15j": 0.9, "couverture_jours": 2.0},
                {"code_produit": "C", "proba_rupture_15j": 0.1, "couverture_jours": 1.0}]
    # Le plus risqué d'abord ; à égalité, la plus faible couverture.
    assert [produit["code_produit"] for produit in calculs.selection_tuile(produits, 15, 2)] == ["B", "A"]
    with pytest.raises(ValueError):
        calculs.selection_tuile(produits, 7, 2)


def test_page_prevision_ventes(base_deux_ans, tmp_path):
    pharmacie = calculs.pharmacie_par_defaut(base_deux_ans)
    chemins = page_prevision_ventes.generer(base_deux_ans, pharmacie, tmp_path, avec_csv=True, afficher=sans_message)
    prevision = donnees_de_la_page(chemins[0])["prevision"]
    assert prevision["disponible"] and len(prevision["semaines_prevues"]) == 4 and len(prevision["semaines_passees"]) == 12
    # Les 4 semaines prévues suivent la dernière semaine connue.
    assert dt.date.fromisoformat(prevision["semaines_prevues"][0]) - dt.date.fromisoformat(prevision["semaines_passees"][-1]) \
        == dt.timedelta(weeks=1)
    # Le total de la page = la somme de la table de la phase 2.
    total_base = base_deux_ans.execute("SELECT SUM(demande_prevue) FROM analyse_prevision_ventes WHERE code_pharmacie = ?",
                                       [pharmacie]).fetchall()[0][0]
    total_page = sum(sum(produit["demande_prevue"]) for produit in prevision["produits"])
    assert total_page == pytest.approx(total_base, abs=1)
    for produit in prevision["produits"]:
        attendu = max(0, round(produit["demande_prevue_4_semaines"] - max(produit["stock_fin"], 0) - produit["en_cours_fournisseur"]))
        assert produit["manque_estime"] == attendu
    assert len(chemins[1].read_text(encoding="utf-8-sig").splitlines()) == len(prevision["produits"]) + 1


def test_prevision_absente_si_moins_de_86_semaines(connexion, pharmacie, tmp_path, chaine, capsys):
    """Le petit jeu (1 an) n'a pas de prévision : le script le dit et n'écrit rien."""
    assert calculs.prevision_des_ventes(connexion, pharmacie) == {"code_pharmacie": pharmacie, "disponible": False}
    assert page_prevision_ventes.main(["--base", str(chaine["base"]), "--sortie", str(tmp_path)]) == 1
    assert "86 semaines" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


# --- Scripts en ligne de commande ---------------------------------------------------
def test_scripts_en_ligne_de_commande(chaine, tmp_path, capsys):
    options = ["--base", str(chaine["base"]), "--sortie", str(tmp_path)]
    assert page_moyenne_ventes_produit.main(options) == 0
    assert page_ventes_tg.main(options + ["--tous"]) == 0
    assert page_ventes_tg_globales.main(options + ["--toutes"]) == 0
    assert page_risques_rupture.main(options + ["--toutes", "--tuile", "8"]) == 0
    noms = sorted(chemin.name for chemin in tmp_path.iterdir())
    assert any(nom.startswith("moyenne_ventes_") for nom in noms)
    assert sum(nom.startswith("ventes_tg_PH") for nom in noms) >= 2
    assert sum(nom.startswith("ventes_tg_globales_") for nom in noms) == 3     # 3 pharmacies, sans la pharmacie test
    assert sum(nom.startswith("risques_rupture_") for nom in noms) == 3


def test_lignes_de_la_tuile_bornees(chaine, tmp_path):
    for valeur in ["0", "21", "-3", "cinq"]:
        with pytest.raises(SystemExit):
            page_risques_rupture.main(["--base", str(chaine["base"]), "--sortie", str(tmp_path), "--tuile", valeur])


def test_produit_inconnu_ignore(chaine, tmp_path, capsys):
    options = ["--base", str(chaine["base"]), "--sortie", str(tmp_path), "--produit", "PARA9999"]
    assert page_moyenne_ventes_produit.main(options) == 1
    assert "Ignoré" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_pharmacie_inconnue_refusee(chaine, tmp_path):
    options = ["--base", str(chaine["base"]), "--sortie", str(tmp_path), "--pharmacie", "PH9999"]
    assert page_ventes_tg_globales.main(options) == 1


# --- Sécurité -----------------------------------------------------------------------
@pytest.mark.parametrize("code_piege", ["PH0001'; DROP TABLE dim_produit; --", "../../etc/passwd", "PARA<script>", ""])
def test_code_piege_refuse(chaine, tmp_path, code_piege):
    options = ["--base", str(chaine["base"]), "--sortie", str(tmp_path), "--produit", code_piege]
    with pytest.raises(SystemExit):
        page_moyenne_ventes_produit.main(options)
    assert list(tmp_path.iterdir()) == []


def test_base_ouverte_en_lecture_seule(connexion):
    with pytest.raises(duckdb.Error):
        connexion.execute("DELETE FROM dim_produit")
    with pytest.raises(duckdb.Error):   # pas d'accès aux fichiers depuis le SQL
        connexion.execute("SELECT * FROM read_csv('/etc/hosts')")


def test_base_trop_ancienne_message_clair(tmp_path, capsys):
    """Une base construite avant l'ajout des analyses : message qui dit quoi relancer, pas d'erreur SQL."""
    ancienne = tmp_path / "ancienne.duckdb"
    with duckdb.connect(str(ancienne)) as connexion_ecriture:
        connexion_ecriture.execute("CREATE TABLE dim_pharmacie AS SELECT 'PH0001' AS code_pharmacie")
    with ouvrir_base(ancienne) as connexion_lecture, pytest.raises(ErreurDeChoix, match="relancer la phase 2"):
        verifier_tables(connexion_lecture, TABLES_PREVISION)
    assert page_prevision_ventes.main(["--base", str(ancienne), "--sortie", str(tmp_path / "pages")]) == 1
    assert "trop ancienne" in capsys.readouterr().out


def test_refuse_un_fichier_qui_n_est_pas_une_base(tmp_path):
    faux = tmp_path / "notes.txt"
    faux.write_text("pas une base", encoding="utf-8")
    with pytest.raises(ErreurDeChoix):
        ouvrir_base(faux)
    with pytest.raises(ErreurDeChoix):
        ouvrir_base(tmp_path / "absente.duckdb")


def test_libelle_piege_reste_du_texte(connexion, pharmacie, tmp_path):
    """Un libellé contenant du HTML ne peut pas fermer le bloc de données ni s'exécuter."""
    code_produit = calculs.produit_le_plus_mis_en_avant(connexion, pharmacie)
    fiche = calculs.fiche_produit(connexion, pharmacie, code_produit, 52)
    fiche["produit"]["libelle"] = "</script><script>alert('piège')</script>"
    chemin = rendu.page_moyenne_ventes_produit(fiche, "<b>Pharmacie</b>", tmp_path / "piege.html")
    html = chemin.read_text(encoding="utf-8")
    assert "alert('piège')" not in html
    assert "<b>Pharmacie</b>" not in html
    assert donnees_de_la_page(chemin)["fiche"]["produit"]["libelle"] == fiche["produit"]["libelle"]


def test_pages_sans_ressource_exterieure_et_sans_innerhtml():
    for fichier in DOSSIER_MODELES.iterdir():
        texte = fichier.read_text(encoding="utf-8")
        # Seule adresse permise : l'espace de noms SVG (ce n'est pas un téléchargement).
        adresses = set(re.findall(r"https?://[^\s\"'`)]+", texte)) - {"http://www.w3.org/2000/svg"}
        assert adresses == set(), f"adresse extérieure dans {fichier.name} : {adresses}"
        assert "innerHTML" not in texte and "outerHTML" not in texte and "eval(" not in texte, fichier.name
        if fichier.suffix == ".j2":
            assert "Content-Security-Policy" in texte and "default-src 'none'" in texte, fichier.name
            assert "| safe" not in texte and "|safe" not in texte, fichier.name


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent")
def test_javascript_sans_erreur_de_syntaxe(tmp_path):
    """Chaque page = outils communs + script de la page : on vérifie la syntaxe de l'ensemble."""
    outils = (DOSSIER_MODELES / "outils_pages.js").read_text(encoding="utf-8")
    for nom in ("moyenne_ventes_produit.js", "ventes_tg.js", "ventes_tg_globales.js", "risques_rupture.js", "prevision_ventes.js"):
        assemblage = tmp_path / nom
        assemblage.write_text(outils + "\n" + (DOSSIER_MODELES / nom).read_text(encoding="utf-8"), encoding="utf-8")
        resultat = subprocess.run(["node", "--check", str(assemblage)], capture_output=True, text=True, check=False)
        assert resultat.returncode == 0, resultat.stderr
