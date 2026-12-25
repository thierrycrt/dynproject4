"""Tests du contrôle des prévisions, sur de petits résultats fabriqués à la main."""
from __future__ import annotations

import duckdb
import pandas as pd
import pytest

import controler_predictions

SEMAINE_A_VENIR = pd.Timestamp("2026-11-30")


@pytest.fixture
def tables_justes() -> dict[str, pd.DataFrame]:
    """Des résultats parfaits : chaque test en abîme un seul."""
    return {
        "analyse_prevision_evaluation": pd.DataFrame({
            "code_pharmacie": ["PH0000", "PH9999"], "methode": "modèle", "horizon": "tous", "wape_pourcent": [0.0, 6.0]}),
        "analyse_prevision_ventes": pd.DataFrame({
            "code_pharmacie": ["PH0000", "PH9999"], "code_produit": ["PR60001", "PR60039"],
            "semaine_cible": SEMAINE_A_VENIR, "demande_prevue": [6.0, 30.0]}),
        "analyse_effet_mises_en_avant": pd.DataFrame({
            "code_pharmacie": "PH9999", "exposition": ["TETE_DE_GONDOLE", "VITRINE_SEULE"],
            "ventes_pendant": [24.0, 90.0], "ventes_attendues_sans_mise_en_avant": [12.0, 60.0]}),
        "analyse_risque_rupture": pd.DataFrame({
            "code_pharmacie": ["PH0000", "PH9999", "PH9999"], "code_produit": ["PR60001", "PR60039", "PR60021"],
            "proba_rupture_15j": [0.0, 0.9, 0.0], "proba_rupture_30j": [0.1, 1.0, 0.0],
            "proba_rupture_60j": [0.4, 1.0, 0.1]}),
        "analyse_risque_rupture_synthese": pd.DataFrame({
            "code_pharmacie": ["PH0000", "PH9999"], "ruptures_actuelles": [0, 1]}),
    }


@pytest.fixture
def lancer(tmp_path, tables_justes):
    """Écrit les fichiers, puis lance le script. Renvoie son code retour."""
    def executer() -> int:
        source, entrepot = tmp_path / "source", tmp_path / "entrepot"
        (source / "_verite_terrain").mkdir(parents=True)
        (entrepot / "analyses").mkdir(parents=True)
        pd.DataFrame({"code_pharmacie": ["PH0000", "PH9999", "PH9999"], "code_produit": ["PR60001", "PR60039", "PR60043"],
                      "effet": ["AUCUN", "COMMANDE_OUBLIEE", "RUPTURE_EN_COURS"], "semaine": "2026-11-30",
                      "quantite_attendue": [6, 30, 12]}).to_csv(
            source / controler_predictions.FICHIER_DEMANDE_ATTENDUE, sep=";", index=False)
        with duckdb.connect() as connexion:
            for nom_table, table in tables_justes.items():
                connexion.from_df(table).write_parquet(str(entrepot / "analyses" / f"{nom_table}.parquet"))
        return controler_predictions.main(["--source", str(source), "--entrepot", str(entrepot)])
    return executer


def test_tout_est_bon(lancer, capsys):
    assert lancer() == 0
    assert "Tous les contrôles sont bons." in capsys.readouterr().out


@pytest.mark.parametrize("code, nom_table, numero_ligne, colonne, valeur_fausse", [
    ("P01", "analyse_prevision_evaluation", 0, "wape_pourcent", 1.5),
    ("P01", "analyse_prevision_evaluation", 1, "wape_pourcent", 10.5),
    ("P02", "analyse_prevision_ventes", 0, "demande_prevue", 6.5),
    ("P02", "analyse_prevision_ventes", 1, "demande_prevue", 20.0),
    ("P03", "analyse_effet_mises_en_avant", 0, "ventes_pendant", 18.0),
    ("P03", "analyse_effet_mises_en_avant", 1, "ventes_pendant", 60.0),
    ("P04", "analyse_risque_rupture", 0, "proba_rupture_60j", 0.6),
    ("P05", "analyse_risque_rupture", 1, "proba_rupture_15j", 0.1),
    ("P06", "analyse_risque_rupture", 2, "proba_rupture_60j", 0.3),
    ("P06", "analyse_risque_rupture_synthese", 1, "ruptures_actuelles", 2),
])
def test_une_seule_erreur_est_trouvee(lancer, tables_justes, capsys, code, nom_table, numero_ligne, colonne, valeur_fausse):
    tables_justes[nom_table].loc[numero_ligne, colonne] = valeur_fausse
    assert lancer() == 1
    echecs = [ligne for ligne in capsys.readouterr().out.splitlines() if ligne.startswith("ÉCHEC")]
    assert len(echecs) == 1 and code in echecs[0]


def test_prevision_absente(lancer, tables_justes):
    tables_justes["analyse_prevision_evaluation"] = tables_justes["analyse_prevision_evaluation"].iloc[[0]]
    assert lancer() == 1


def test_verite_terrain_absente(tmp_path):
    with pytest.raises(SystemExit):
        controler_predictions.main(["--source", str(tmp_path), "--entrepot", str(tmp_path)])
