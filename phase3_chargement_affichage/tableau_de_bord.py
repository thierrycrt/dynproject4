"""Phase 3, étape 2 : tableau de bord.

Lancer (depuis la racine du dépôt) :
    streamlit run phase3_chargement_affichage/tableau_de_bord.py --server.address 127.0.0.1

La base est lue en lecture seule. Son chemin vient de la variable DYNPROJECT_BASE,
sinon c'est data/dynproject3.duckdb.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import duckdb
import polars as pl
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from affichage import graphiques, onglets_analyses, requetes  # noqa: E402
from affichage.requetes import Filtres  # noqa: E402

DOSSIER_PROJET = Path(__file__).resolve().parent.parent
CHEMIN_BASE = Path(os.environ.get("DYNPROJECT_BASE", DOSSIER_PROJET / "data" / "dynproject3.duckdb"))
# Au-delà, le graphique par pharmacie serait illisible : il montre les plus gros chiffres d'affaires.
PHARMACIES_MAXIMUM_DU_GRAPHIQUE = 30


def euros(valeur) -> str:
    """1234567.8 -> « 1 234 568 € »."""
    return "—" if valeur is None else f"{valeur:,.0f} €".replace(",", " ")


def millions_euros(valeur) -> str:
    """20870751 -> « 20,9 M€ »."""
    return "—" if valeur is None else f"{valeur / 1_000_000:.1f} M€".replace(".", ",")


def nombre(valeur) -> str:
    return "—" if valeur is None else f"{valeur:,.0f}".replace(",", " ")


@st.cache_resource
def ouvrir_base(chemin: str) -> duckdb.DuckDBPyConnection:
    """La base, ouverte une seule fois, en lecture seule : le tableau de bord ne peut rien modifier.

    Cette connexion est commune à tous les affichages. Elle ne sert qu'à créer des curseurs (voir main).
    """
    return duckdb.connect(chemin, read_only=True)


def voir_les_donnees(tableau, titre: str = "Voir les données") -> None:
    with st.expander(titre):
        st.dataframe(tableau, hide_index=True, width="stretch")


def barre_laterale(connexion) -> Filtres:
    st.sidebar.header("Filtres")
    pharmacies = requetes.liste_pharmacies(connexion)
    avec_test = st.sidebar.checkbox("Inclure les pharmacies test (PH0000, PH9999)", value=False)
    if not avec_test:
        pharmacies = pharmacies.filter(~pl.col("est_pharmacie_test"))
    libelles = {ligne["code_pharmacie"]: f"{ligne['code_pharmacie']} — {ligne['nom_pharmacie']} ({ligne['ville']})"
                for ligne in pharmacies.iter_rows(named=True)}
    choisies = st.sidebar.multiselect("Pharmacies", options=list(libelles), format_func=lambda code: libelles[code],
                                      placeholder="Toutes les pharmacies")
    mois = requetes.liste_mois(connexion)
    mois_debut, mois_fin = st.sidebar.select_slider("Période", options=mois, value=(mois[0], mois[-1]))
    informations = requetes.informations_chargement(connexion)
    st.sidebar.caption(f"Base chargée le {informations["date_chargement"][0]:%d/%m/%Y à %H:%M}.")
    return Filtres(pharmacies=tuple(choisies or libelles), mois_debut=mois_debut, mois_fin=mois_fin)


def onglet_vue_ensemble(connexion, filtres: Filtres) -> None:
    indicateurs = requetes.indicateurs(connexion, filtres)
    colonnes = st.columns(5)
    colonnes[0].metric("Chiffre d'affaires TTC", millions_euros(indicateurs["chiffre_affaires_ttc"]),
                       help=euros(indicateurs["chiffre_affaires_ttc"]))
    colonnes[1].metric("Marge estimée HT", millions_euros(indicateurs["marge_estimee_ht"]),
                       help=euros(indicateurs["marge_estimee_ht"]))
    colonnes[2].metric("Taux de marge", "—" if indicateurs["taux_de_marge"] is None
                       else f"{100 * indicateurs['taux_de_marge']:.1f} %".replace(".", ","))
    colonnes[3].metric("Tickets", nombre(indicateurs["nombre_tickets"]))
    colonnes[4].metric("Panier moyen TTC", "—" if indicateurs["panier_moyen_ttc"] is None
                       else f"{indicateurs['panier_moyen_ttc']:.2f} €".replace(".", ","))

    st.subheader("Chiffre d'affaires par mois")
    par_mois = requetes.chiffre_affaires_par_mois(connexion, filtres)
    st.altair_chart(graphiques.courbe_mensuelle(par_mois, "chiffre_affaires_ttc", "CA TTC (€)"),
                    width="stretch")
    voir_les_donnees(par_mois)

    gauche, droite = st.columns(2)
    with gauche:
        st.subheader("Par catégorie")
        par_categorie = requetes.chiffre_affaires_par_categorie(connexion, filtres)
        st.altair_chart(graphiques.barres_horizontales(par_categorie, "chiffre_affaires_ttc", "categorie", "CA TTC (€)",
                                                       infos=["taux_de_marge_pourcent"]), width="stretch")
        voir_les_donnees(par_categorie)
    with droite:
        st.subheader("Par pharmacie")
        par_pharmacie = requetes.comparaison_pharmacies(connexion, filtres)
        premieres_pharmacies = par_pharmacie.head(PHARMACIES_MAXIMUM_DU_GRAPHIQUE)     # déjà triées par CA
        st.altair_chart(graphiques.barres_horizontales(premieres_pharmacies, "chiffre_affaires_ttc", "pharmacie",
                                                       "CA TTC (€)", infos=["panier_moyen_ttc", "tickets_par_jour"]),
                        width="stretch")
        if len(par_pharmacie) > PHARMACIES_MAXIMUM_DU_GRAPHIQUE:
            st.caption(f"Les {PHARMACIES_MAXIMUM_DU_GRAPHIQUE} premières pharmacies sur {nombre(len(par_pharmacie))}. "
                       "La liste complète est dans « Voir les données ».")
        voir_les_donnees(par_pharmacie)


def onglet_produits(connexion, filtres: Filtres) -> None:
    st.markdown("Classement **ABC** sur les 12 derniers mois : les produits **A** font 80 % du chiffre d'affaires, "
                "les **B** les 15 % suivants, les **C** les 5 % restants.")
    code_pharmacie = st.selectbox("Pharmacie", options=list(filtres.pharmacies))
    repartition = requetes.repartition_abc(connexion, code_pharmacie)
    colonnes = st.columns(3)
    for colonne, classe in zip(colonnes, repartition.iter_rows(named=True)):
        colonne.metric(f"Produits {classe['classe_abc']}", nombre(classe["nombre_produits"]),
                       help=f"CA HT 12 mois : {euros(classe['chiffre_affaires_ht_12_mois'])}")
    st.subheader("Les 20 meilleurs produits")
    st.dataframe(requetes.meilleurs_produits(connexion, code_pharmacie), hide_index=True, width="stretch")

    st.subheader("Saisonnalité des catégories")
    st.caption("Indice 1 = mois moyen ; 2 = mois deux fois plus fort. Toutes pharmacies réelles confondues.")
    saison = requetes.saisonnalite(connexion)
    st.altair_chart(graphiques.carte_saisonnalite(saison), width="stretch")
    # Une ligne par catégorie, une colonne par mois.
    tableau_saison = (saison.sort("numero_mois").with_columns(pl.format("mois {}", "numero_mois").alias("nom_colonne"))
                      .pivot(on="nom_colonne", index="categorie", values="indice_saisonnier").sort("categorie"))
    voir_les_donnees(tableau_saison)


def onglet_tetes_de_gondole(connexion) -> None:
    st.markdown(
        "Les tickets ne disent pas si un produit était mis en avant. L'effet est **estimé** : on compare les ventes "
        "pendant la mise en avant à celles d'avant, corrigées par l'évolution du même produit dans les pharmacies "
        "qui ne le mettent pas en avant. **Effet ×1,8 = +80 % de ventes.**")
    par_exposition = requetes.effet_par_exposition(connexion)
    colonnes = st.columns(len(par_exposition))
    noms = {"TETE_DE_GONDOLE": "Tête de gondole", "VITRINE_SEULE": "Vitrine seule",
            "VITRINE_ET_TETE_DE_GONDOLE": "Vitrine + tête de gondole"}
    for colonne, ligne in zip(colonnes, par_exposition.iter_rows(named=True)):
        colonne.metric(noms.get(ligne["exposition"], ligne["exposition"]),
                       f"×{ligne['effet_moyen']:.2f}".replace(".", ","),
                       help=f"{nombre(ligne['nombre_diffusions'])} diffusions, "
                            f"{nombre(ligne['ventes_supplementaires'])} unités vendues en plus")
    st.subheader("Effet des têtes de gondole par catégorie")
    par_categorie = requetes.effet_tetes_de_gondole_par_categorie(connexion)
    st.altair_chart(graphiques.barres_effet(par_categorie, "categorie"), width="stretch")
    voir_les_donnees(par_categorie)


def onglet_achats_stock(connexion, filtres: Filtres) -> None:
    st.subheader("Unités gratuites obtenues des laboratoires")
    gratuites = requetes.unites_gratuites(connexion)
    annee = st.selectbox("Année", options=sorted(set(gratuites["annee"]), reverse=True))
    gratuites_annee = gratuites.filter(pl.col("annee") == annee)
    st.metric("Valeur des unités gratuites HT", euros(gratuites_annee["valeur_unites_gratuites_ht"].sum()))
    st.altair_chart(graphiques.barres_horizontales(gratuites_annee, "valeur_unites_gratuites_ht", "fournisseur",
                                                   "Valeur HT (€)", infos=["taux_gratuite_pourcent"]),
                    width="stretch")
    voir_les_donnees(gratuites_annee)

    st.subheader("Service des fournisseurs")
    service = requetes.service_fournisseurs(connexion)
    st.dataframe(service, hide_index=True, width="stretch")

    st.subheader("Stock de fin de mois")
    stock = requetes.stock_par_mois(connexion, filtres)
    gauche, droite = st.columns(2)
    with gauche:
        st.altair_chart(graphiques.courbe_mensuelle(stock, "valeur_stock_ht", "Valeur du stock HT (€)"),
                        width="stretch")
    with droite:
        st.altair_chart(graphiques.courbe_mensuelle(stock, "couverture_jours_moyenne", "Couverture (jours de vente)",
                                                    format_valeur=".0f"), width="stretch")
    voir_les_donnees(stock)


def onglet_qualite(connexion) -> None:
    if not {"qualite_par_table", "qualite_par_regle"} <= requetes.tables_disponibles(connexion):
        st.info("Résumé qualité absent : relance le chargement avec --controle data/controle.")
        return
    st.markdown("Résultat de la **phase 1** : chaque ligne lue est gardée, corrigée, isolée ou mise en quarantaine.")
    par_table = requetes.qualite_par_table(connexion)
    colonnes = st.columns(4)
    colonnes[0].metric("Lignes lues", nombre(par_table["lignes_lues"].sum()))
    colonnes[1].metric("En quarantaine", nombre(par_table["lignes_rejetees"].sum()))
    colonnes[2].metric("Isolées (retours)", nombre(par_table["lignes_isolees"].sum()))
    colonnes[3].metric("Valeurs corrigées", nombre(par_table["valeurs_corrigees"].sum()))
    st.subheader("Par règle")
    st.dataframe(requetes.qualite_par_regle(connexion), hide_index=True, width="stretch")
    st.subheader("Par table")
    st.dataframe(par_table, hide_index=True, width="stretch")


def afficher_onglets(connexion) -> None:
    """Les filtres, puis tous les onglets."""
    filtres = barre_laterale(connexion)
    # Date du chargement : sert à vider le cache des analyses quand la base est rechargée.
    version = str(requetes.informations_chargement(connexion)["date_chargement"][0])
    onglets = st.tabs(["Vue d'ensemble", "Produits", "Moyenne des ventes produit", "Têtes de gondole", "Ventes TG",
                       "Ventes TG globales", "Achats et stock", "Risque de rupture", "Prévision des ventes",
                       "Qualité des données"])
    with onglets[0]:
        onglet_vue_ensemble(connexion, filtres)
    with onglets[1]:
        onglet_produits(connexion, filtres)
    with onglets[2]:
        onglets_analyses.onglet_moyenne_ventes_produit(connexion, filtres.pharmacies, version)
    with onglets[3]:
        onglet_tetes_de_gondole(connexion)
    with onglets[4]:
        onglets_analyses.onglet_ventes_tg(connexion, filtres.pharmacies, version)
    with onglets[5]:
        onglets_analyses.onglet_ventes_tg_globales(connexion, filtres.pharmacies, version)
    with onglets[6]:
        onglet_achats_stock(connexion, filtres)
    with onglets[7]:
        onglets_analyses.onglet_risque_rupture(connexion, filtres.pharmacies, version)
    with onglets[8]:
        onglets_analyses.onglet_prevision(connexion, filtres.pharmacies, version)
    with onglets[9]:
        onglet_qualite(connexion)


def main() -> None:
    st.set_page_config(page_title="dynproject3 — parapharmacie", layout="wide")
    st.title("Parapharmacie — tableau de bord")
    if not CHEMIN_BASE.is_file():
        st.error(f"Base introuvable : {CHEMIN_BASE}. Lance d'abord phase3_chargement_affichage/charger.py.")
        st.stop()
    # Un curseur par affichage : deux affichages en même temps (deux onglets du navigateur, un clic pendant
    # un calcul) ne doivent jamais partager une connexion, sinon leurs résultats peuvent se mélanger.
    with ouvrir_base(str(CHEMIN_BASE)).cursor() as connexion:
        afficher_onglets(connexion)


main()
