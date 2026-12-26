"""Onglets du tableau de bord pour les analyses reprises de la V2.

  - Moyenne des ventes d'un produit ;
  - Ventes d'une tête de gondole (ou d'une vitrine) ;
  - Ventes de toutes les têtes de gondole ;
  - Risque de rupture ;
  - Prévision des ventes des 4 semaines à venir.

Les chiffres viennent de pages_html/calculs.py (mêmes règles que la V2, mêmes chiffres que l'API).
Chaque onglet choisit sa pharmacie parmi celles du filtre de la barre latérale.
"""
from __future__ import annotations

import datetime as dt

import polars as pl
import streamlit as st

from affichage import graphiques, tuile
from affichage.tableaux import csv_pour_excel, tableau_de_lignes
from pages_html import calculs
from pages_html.options import (TABLES_MISES_EN_AVANT, TABLES_PREVISION, TABLES_RISQUE_RUPTURE, ErreurDeChoix,
                                verifier_tables)

PERIODES_PARC = {"3 derniers mois": 13, "6 derniers mois": 26, "12 derniers mois": 52, "24 derniers mois": 104}
DUREES_FICHES = {"26 semaines": 26, "52 semaines": 52, "104 semaines": 104}
# Un tiret à la place d'une campagne absente.
CAMPAGNE_OU_TIRET = pl.col("campagne").cast(pl.String).fill_null("—")


# ---------------------------------------------------------------------------------- formats
def nombre(valeur, decimales: int = 0) -> str:
    """1234.5 -> « 1 234 » ; None -> « — »."""
    if valeur is None:
        return "—"
    return f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")


def euros(valeur) -> str:
    return "—" if valeur is None else f"{nombre(valeur)} €"


def ecart(pourcent, decimales: int = 0) -> str:
    """12 -> « +12 % » ; -5 -> « −5 % »."""
    if pourcent is None:
        return "—"
    return ("+" if pourcent >= 0 else "−") + nombre(abs(pourcent), decimales) + " %"


def tables_presentes(connexion, tables: tuple[str, ...]) -> bool:
    """Affiche un message clair si la base a été construite avant ces analyses."""
    try:
        verifier_tables(connexion, tables)
    except ErreurDeChoix as erreur:
        st.info(str(erreur).replace("La base est trop ancienne", "\n\nLa base est trop ancienne"))
        return False
    return True


@st.cache_data(show_spinner=False)
def noms_des_pharmacies(_connexion, version: str) -> dict[str, str]:
    """Tous les noms en une requête, gardés en mémoire : une requête par pharmacie serait trop lente."""
    return calculs.noms_des_pharmacies(_connexion)


def choisir_pharmacie(connexion, codes_pharmacies: tuple[str, ...], version: str, cle: str, colonne=st) -> str:
    # format_func : un code inconnu reste affiché tel quel (jamais « None »).
    noms = noms_des_pharmacies(connexion, version)
    return colonne.selectbox("Pharmacie", options=list(codes_pharmacies), key=cle,
                             format_func=lambda code: noms.get(code, code))


def ecrire_points(points: list[str]) -> None:
    """Points d'attention : une puce par point."""
    st.markdown("\n".join(f"- {point}" for point in points))


# ---------------------------------------------------------------------------------- calculs en cache
# Le paramètre « version » (date du chargement de la base) vide le cache quand la base est rechargée.
# Les paramètres qui commencent par « _ » ne servent pas à reconnaître un calcul déjà fait (connexion).
@st.cache_data(show_spinner="Calcul de la fiche produit…")
def fiche_produit(_connexion, version: str, code_pharmacie: str, code_produit: str, nombre_semaines: int) -> dict:
    return calculs.fiche_produit(_connexion, code_pharmacie, code_produit, nombre_semaines)


@st.cache_data(show_spinner="Calcul de la fiche emplacement…")
def fiche_emplacement(_connexion, version: str, code_pharmacie: str, code_emplacement: str, nombre_semaines: int) -> dict:
    return calculs.fiche_emplacement(_connexion, code_pharmacie, code_emplacement, nombre_semaines)


@st.cache_data(show_spinner="Calcul des têtes de gondole…")
def performance_parc(_connexion, version: str, code_pharmacie: str, nombre_semaines: int) -> dict:
    return calculs.performance_parc(_connexion, code_pharmacie, nombre_semaines)


@st.cache_data(show_spinner=False)
def risques_rupture(_connexion, version: str, code_pharmacie: str) -> dict:
    return calculs.risques_rupture_de_la_pharmacie(_connexion, code_pharmacie)


@st.cache_data(show_spinner="Lecture de la prévision…")
def prevision_des_ventes(_connexion, version: str, code_pharmacie: str) -> dict:
    return calculs.prevision_des_ventes(_connexion, code_pharmacie)


# ---------------------------------------------------------------------------------- 1. moyenne des ventes d'un produit
def onglet_moyenne_ventes_produit(connexion, codes_pharmacies: tuple[str, ...], version: str) -> None:
    if not tables_presentes(connexion, TABLES_MISES_EN_AVANT):
        return
    gauche, milieu, droite = st.columns([2, 3, 1])
    code_pharmacie = choisir_pharmacie(connexion, codes_pharmacies, version, "produit_pharmacie", gauche)
    produits = calculs.produits_de_la_pharmacie(connexion, code_pharmacie, None, 2000)
    libelles = {ligne["code_produit"]: f"{ligne['code_produit']} · {ligne['libelle']} "
                                       f"({ligne['nombre_diffusions']} mises en avant)"
                for ligne in produits.iter_rows(named=True)}
    code_produit = milieu.selectbox("Produit (le plus mis en avant d'abord)", options=list(libelles),
                                    format_func=lambda code: libelles.get(code, code), key="produit_code")
    nombre_semaines = DUREES_FICHES[droite.selectbox("Période", options=list(DUREES_FICHES), index=1, key="produit_duree")]
    fiche = fiche_produit(connexion, version, code_pharmacie, code_produit, nombre_semaines)
    produit, chiffres = fiche["produit"], fiche["indicateurs"]
    st.caption(f"{produit['categorie']} · {produit['marque']} · fournisseur {produit['code_fournisseur']} · "
               f"{nombre(produit['prix_vente_ttc'], 2)} € TTC · du {fiche['debut']:%d/%m/%Y} au {fiche['fin']:%d/%m/%Y}")

    colonnes = st.columns(6)
    colonnes[0].metric("CA TTC", euros(chiffres["montant_ttc"]),
                       help=f"dont {euros(chiffres['montant_pendant_diffusion'])} en semaines mises en avant")
    colonnes[1].metric("Unités vendues", nombre(chiffres["quantite_vendue"]),
                       help=f"{nombre(chiffres['quantite_vendue'] / nombre_semaines, 1)} par semaine en moyenne")
    colonnes[2].metric("Mises en avant", nombre(chiffres["nombre_diffusions"]),
                       help=f"{chiffres['nombre_diffusions_tete_de_gondole']} en tête de gondole, "
                            f"{chiffres['nombre_diffusions_vitrine']} en vitrine, "
                            f"{chiffres['nombre_semaines_diffusion']} semaines différentes")
    colonnes[3].metric("Moyenne hebdo : mise en avant / hors",
                       f"{nombre(chiffres['moyenne_semaine_diffusion'], 1)} / {nombre(chiffres['moyenne_semaine_hors_diffusion'], 1)}",
                       help=f"écart brut {ecart(chiffres['ecart_brut_pourcent'])}, non corrigé de la saison")
    colonnes[4].metric("Écart vs référence", ecart(chiffres["ecart_reference_pourcent"]),
                       help="ventes des semaines mises en avant / ventes attendues sans mise en avant − 1, "
                            "corrigé de la saisonnalité (année précédente)")
    colonnes[5].metric("Semaines en rupture", nombre(chiffres["nombre_semaines_rupture"]),
                       help=f"{nombre(chiffres['ventes_perdues'])} ventes perdues")

    st.subheader("Ventes hebdomadaires et périodes de mise en avant")
    st.caption("Bandes orange : passages en tête de gondole ou en vitrine, avec l'écart à la référence. "
               "Tirets : référence sans mise en avant.")
    st.altair_chart(graphiques.ventes_par_semaine(tableau_de_lignes(fiche["semaines"]),
                                                  tableau_de_lignes(fiche["bandes"])),
                    width="stretch")
    gauche, droite = st.columns([5, 6])
    with gauche:
        st.subheader("Ventes mensuelles")
        st.altair_chart(graphiques.ventes_par_mois_avec_et_sans(tableau_de_lignes(fiche["mois"])), width="stretch")
        if any(mois["partiel"] for mois in fiche["mois"]):
            st.caption("\\* mois incomplet : la période commence ou se termine en cours de mois.")
    with droite:
        st.subheader("Mises en avant de la période")
        diffusions = tableau_de_lignes(fiche["diffusions"])
        if diffusions.is_empty():
            st.info("Aucune mise en avant sur la période.")
        else:
            st.dataframe(diffusions.with_columns(CAMPAGNE_OU_TIRET).select(
                             "date_debut", "date_fin", "nombre_semaines", "emplacement", "campagne",
                             "quantite_vendue", "reference", "ecart_pourcent", "rupture"),
                         hide_index=True, width="stretch", column_config={
                             "date_debut": st.column_config.DateColumn("Début", format="DD/MM/YY"),
                             "date_fin": st.column_config.DateColumn("Fin", format="DD/MM/YY"),
                             "nombre_semaines": "Semaines", "emplacement": "Emplacement", "campagne": "Campagne",
                             "quantite_vendue": "Vendu", "reference": st.column_config.NumberColumn("Réf.", format="%.1f"),
                             "ecart_pourcent": st.column_config.NumberColumn("Écart (%)", format="%+d"),
                             "rupture": "Rupture"})

    st.subheader("Points d'attention")
    points = []
    if chiffres["nombre_diffusions"] == 0:
        points.append("Aucune mise en avant sur la période : impossible d'en mesurer l'effet.")
    if not diffusions.is_empty() and diffusions["date_debut"].is_duplicated().any():
        points.append("**Mises en avant simultanées** : le produit est sur deux emplacements la même semaine. "
                      "L'effet propre de chaque emplacement ne peut pas être isolé.")
    if chiffres["nombre_semaines_diffusion_en_rupture"]:
        points.append(f"**Mise en avant pendant une rupture** : {chiffres['nombre_semaines_diffusion_en_rupture']} semaine(s). "
                      "Elles sont exclues de l'écart à la référence. Vérifier le stock avant de programmer une mise en avant.")
    if chiffres["nombre_semaines_rupture"]:
        points.append(f"**Ruptures** : {chiffres['nombre_semaines_rupture']} semaine(s), {nombre(chiffres['ventes_perdues'])} "
                      "ventes perdues. Les ventes de ces semaines sous-estiment la demande réelle.")
    points.append(f"**Écart brut ou corrigé** : l'écart brut ({ecart(chiffres['ecart_brut_pourcent'])}) mélange les saisons ; "
                  f"l'écart à la référence ({ecart(chiffres['ecart_reference_pourcent'])}) compare à la même période "
                  "de l'année précédente, recalée au niveau actuel.")
    ecrire_points(points)


# ---------------------------------------------------------------------------------- 2. ventes d'une tête de gondole
def onglet_ventes_tg(connexion, codes_pharmacies: tuple[str, ...], version: str) -> None:
    if not tables_presentes(connexion, TABLES_MISES_EN_AVANT):
        return
    gauche, milieu, droite = st.columns([2, 3, 1])
    code_pharmacie = choisir_pharmacie(connexion, codes_pharmacies, version, "tg_pharmacie", gauche)
    emplacements = calculs.emplacements_de_la_pharmacie(connexion, code_pharmacie)
    libelles = {ligne["code_emplacement"]: f"{ligne['code_emplacement']} · {ligne['libelle_emplacement']} "
                                           f"({ligne['nombre_diffusions']} mises en avant)"
                for ligne in emplacements.iter_rows(named=True)}
    code_emplacement = milieu.selectbox("Emplacement", options=list(libelles), key="tg_code",
                                        format_func=lambda code: libelles.get(code, code))
    nombre_semaines = DUREES_FICHES[droite.selectbox("Période", options=list(DUREES_FICHES), index=1, key="tg_duree")]
    fiche = fiche_emplacement(connexion, version, code_pharmacie, code_emplacement, nombre_semaines)
    chiffres = fiche["indicateurs"]
    par_produit = tableau_de_lignes(fiche["par_produit"])
    # Couleur d'un produit : son rang (le plus vendu d'abord) ; au-delà de 8 produits, gris.
    couleurs = {code: graphiques.PALETTE[rang] if rang < len(graphiques.PALETTE) else graphiques.COULEUR_AUTRES
                for rang, code in enumerate(produit["code_produit"] for produit in fiche["par_produit"])}

    colonnes = st.columns(6)
    colonnes[0].metric("Produits mis en avant", nombre(chiffres["nombre_produits"]),
                       help=f"{chiffres['nombre_diffusions']} mises en avant sur la période")
    colonnes[1].metric("Occupation", f"{chiffres['taux_occupation_pourcent']} %",
                       help=f"{chiffres['nombre_semaines_occupees']} semaines occupées sur {nombre_semaines} ; "
                            f"jusqu'à {chiffres['produits_maximum_meme_semaine']} produits la même semaine")
    colonnes[2].metric("Ventes sur l'emplacement", nombre(chiffres["quantite_vendue"]), help=f"{euros(chiffres['montant_ttc'])} TTC")
    colonnes[3].metric("Écart brut", ecart(chiffres["ecart_brut_pourcent"]),
                       help="vs la moyenne hors mise en avant de chaque produit, saisons mélangées")
    colonnes[4].metric("Écart vs référence", ecart(chiffres["ecart_reference_pourcent"]),
                       help=f"≈ {nombre(chiffres['gain_estime_unites'])} unités en plus, corrigé de la saison")
    colonnes[5].metric("Ruptures pendant la mise en avant", nombre(chiffres["nombre_semaines_rupture"]),
                       help=f"semaines-produits · {nombre(chiffres['ventes_perdues'])} ventes perdues")

    if par_produit.is_empty():
        st.info("Aucun produit mis en avant sur cet emplacement pendant la période.")
        return
    st.subheader("Ventes par produit sur l'emplacement")
    st.caption("Unités vendues pendant les semaines sur l'emplacement (couleur du produit), à côté de la référence sans mise en avant (gris).")
    st.altair_chart(graphiques.vendu_et_reference_par_produit(par_produit, couleurs), width="stretch")
    st.dataframe(par_produit, hide_index=True, width="stretch", column_config={
        "code_produit": "Code", "libelle": "Produit", "nombre_diffusions": "Mises en avant", "nombre_semaines": "Semaines",
        "quantite_vendue": "Vendu", "montant_ttc": st.column_config.NumberColumn("CA TTC (€)", format="%.0f"),
        "reference": st.column_config.NumberColumn("Réf.", format="%.1f"),
        "ecart_reference_pourcent": st.column_config.NumberColumn("Écart corrigé (%)", format="%+d"),
        "moyenne_hors_diffusion": st.column_config.NumberColumn("Moyenne hors mise en avant", format="%.1f"),
        "ecart_brut_pourcent": st.column_config.NumberColumn("Écart brut (%)", format="%+d"),
        "nombre_semaines_rupture": "Semaines en rupture", "ventes_perdues": "Ventes perdues"})

    st.subheader("Occupation semaine par semaine")
    st.caption("Unités vendues par les produits présents sur l'emplacement ; tirets : référence sans mise en avant. "
               "Les 8 produits les plus vendus ont leur couleur, les autres sont en gris.")
    noms = dict(par_produit.select("code_produit", "libelle").iter_rows())
    lignes = tableau_de_lignes([{"semaine": semaine["semaine"], "code_produit": present["code_produit"],
                                 "libelle": noms.get(present["code_produit"], present["code_produit"]),
                                 "quantite_vendue": present["quantite_vendue"], "rupture": "oui" if present["rupture"] else "non"}
                                for semaine in fiche["semaines"] for present in semaine["produits"]])
    references = tableau_de_lignes([{"semaine": semaine["semaine"], "reference": semaine["reference"]}
                                    for semaine in fiche["semaines"]])
    st.altair_chart(graphiques.occupation_par_semaine(lignes, references, couleurs), width="stretch")

    st.subheader("Mises en avant de la période")
    diffusions = tableau_de_lignes(fiche["diffusions"]).with_columns(CAMPAGNE_OU_TIRET)
    st.dataframe(diffusions.select("date_debut", "date_fin", "nombre_semaines", "code_produit", "libelle", "campagne",
                                   "quantite_vendue", "reference", "ecart_pourcent", "rupture", "aussi_ailleurs"),
                 hide_index=True, width="stretch", column_config={
                     "date_debut": st.column_config.DateColumn("Début", format="DD/MM/YY"),
                     "date_fin": st.column_config.DateColumn("Fin", format="DD/MM/YY"),
                     "nombre_semaines": "Semaines", "code_produit": "Code", "libelle": "Produit", "campagne": "Campagne",
                     "quantite_vendue": "Vendu", "reference": st.column_config.NumberColumn("Réf.", format="%.1f"),
                     "ecart_pourcent": st.column_config.NumberColumn("Écart (%)", format="%+d"),
                     "rupture": "Rupture", "aussi_ailleurs": "Aussi sur un autre emplacement"})

    st.subheader("Points d'attention")
    points = []
    if diffusions["aussi_ailleurs"].any():
        points.append(f"**Mises en avant simultanées** : {diffusions["aussi_ailleurs"].sum()} mise(s) en avant la même semaine "
                      "qu'une mise en avant du même produit sur un autre emplacement. L'effet propre de cet emplacement ne peut pas être isolé.")
    if chiffres["produits_maximum_meme_semaine"] > 1:
        points.append(f"**Emplacement partagé** : jusqu'à {chiffres['produits_maximum_meme_semaine']} produits la même semaine. "
                      "L'effet d'une mise en avant dépend aussi de ses voisins.")
    if chiffres["nombre_semaines_rupture"]:
        points.append(f"**Ruptures** : {chiffres['nombre_semaines_rupture']} semaine(s)-produit(s) en rupture pendant une mise en avant, "
                      "exclues de l'écart corrigé. Vérifier le stock avant de programmer l'emplacement.")
    # Un écart inconnu (case vide) n'est jamais compté comme contraire.
    contraires = par_produit.filter((pl.col("ecart_brut_pourcent") >= 0) != (pl.col("ecart_reference_pourcent") >= 0))
    if not contraires.is_empty():
        points.append(f"**Saisonnalité** : pour {', '.join(contraires['libelle'])}, l'écart brut et l'écart corrigé sont de signes opposés : "
                      "seul l'écart corrigé tient compte de la période.")
    points.append(f"**Écart brut ou corrigé** : brut {ecart(chiffres['ecart_brut_pourcent'])} (saisons mélangées), "
                  f"corrigé {ecart(chiffres['ecart_reference_pourcent'])} (même période de l'année précédente, recalée).")
    ecrire_points(points)


# ---------------------------------------------------------------------------------- 3. ventes de toutes les têtes de gondole
def onglet_ventes_tg_globales(connexion, codes_pharmacies: tuple[str, ...], version: str) -> None:
    if not tables_presentes(connexion, TABLES_MISES_EN_AVANT):
        return
    gauche, droite = st.columns([2, 3])
    code_pharmacie = choisir_pharmacie(connexion, codes_pharmacies, version, "parc_pharmacie", gauche)
    libelle_periode = droite.radio("Période", options=list(PERIODES_PARC), index=2, horizontal=True, key="parc_periode")
    # La couleur d'un emplacement vient de son rang sur 12 mois : elle ne change pas avec la période choisie.
    reference = performance_parc(connexion, version, code_pharmacie, 52)
    couleurs = {ligne["code_emplacement"]: couleur
                for ligne, couleur in zip(reference["par_emplacement"], graphiques.PALETTE)}
    performance = performance_parc(connexion, version, code_pharmacie, PERIODES_PARC[libelle_periode])
    chiffres = performance["indicateurs"]
    st.caption(f"Du {performance['debut']:%d/%m/%Y} au {performance['fin'] + dt.timedelta(days=6):%d/%m/%Y}")

    colonnes = st.columns(4)
    colonnes[0].metric("Évolution du chiffre d'affaires", ecart(chiffres["evolution_montant_pourcent"], 1),
                       help=f"CA avec mise en avant {euros(chiffres['montant_avec_mise_en_avant'])} ; "
                            f"CA de référence {euros(chiffres['montant_reference'])}")
    colonnes[1].metric("CA additionnel", ("+" if chiffres["montant_additionnel"] >= 0 else "") + euros(chiffres["montant_additionnel"]),
                       help="ventes faites en plus grâce aux mises en avant")
    colonnes[2].metric("Évolution des volumes", ecart(chiffres["evolution_quantite_pourcent"], 1),
                       help=f"{nombre(chiffres['quantite_avec_mise_en_avant'])} unités vendues, "
                            f"{nombre(chiffres['quantite_reference'])} attendues sans mise en avant")
    colonnes[3].metric("Produits en hausse", f"{chiffres['nombre_produits_en_hausse']}/{chiffres['nombre_produits']}",
                       help="produits vendus au-dessus de leur référence sur leurs semaines de mise en avant")

    st.subheader("Performance par emplacement")
    par_emplacement = tableau_de_lignes(performance["par_emplacement"])
    if par_emplacement.is_empty():
        st.info("Aucune mise en avant sur la période.")
        return
    # La barre de progression va jusqu'au plus grand gain, au moins 1 % (aucun gain connu : None).
    gain_maximum = float(max(1, par_emplacement["gain_moyen_pourcent"].max() or 1))
    st.dataframe(par_emplacement, hide_index=True, width="stretch", column_config={
        "code_emplacement": "Code", "libelle": "Emplacement", "type_emplacement": "Type",
        "nombre_diffusions": "Mises en avant", "nombre_produits": "Produits", "nombre_semaines_produit": "Semaines-produits",
        "taux_occupation_pourcent": st.column_config.NumberColumn("Occupation (%)", format="%d"),
        "montant_ttc": st.column_config.NumberColumn("CA TTC (€)", format="%.0f"),
        "gain_moyen_pourcent": st.column_config.ProgressColumn(
            "Gain moyen (%)", format="%+.0f", min_value=0, max_value=gain_maximum),
        "montant_additionnel": st.column_config.NumberColumn("CA additionnel (€)", format="%+.0f"),
        "rentabilite": st.column_config.NumberColumn("Rentabilité", format="× %.1f",
                                                     help="CA additionnel ÷ coût supposé des semaines d'emplacement")})

    st.subheader("CA additionnel mois par mois")
    mensuel = tableau_de_lignes([{"mois": mois["mois"], "partiel": mois["partiel"], "code_emplacement": code,
                                  "montant_additionnel": valeur}
                                 for mois in performance["mensuel"] for code, valeur in mois["par_emplacement"].items()])
    st.altair_chart(graphiques.ca_additionnel_par_mois(mensuel, couleurs), width="stretch")
    if mensuel["partiel"].any():
        st.caption("\\* mois incomplet : la période commence ou se termine en cours de mois.")

    st.subheader("Méthode et limites")
    ecrire_points([
        "**Référence sans mise en avant** : ventes de la même période l'année précédente (lissées sur 3 semaines), "
        "recalées sur le niveau des 4 semaines avant la mise en avant. **CA de référence** = référence × prix de la semaine.",
        f"**Semaines en rupture exclues** des évolutions et des gains ({chiffres['nombre_semaines_rupture_exclues']} semaines-produits).",
        "**Produit sur deux emplacements la même semaine** : compté une fois dans le global, gain partagé à parts égales.",
        f"**Rentabilité** = CA additionnel ÷ (semaines-produits × {nombre(chiffres['cout_semaine'])} €). "
        "Ce coût est une **hypothèse** : aucun tarif n'existe dans les données.",
    ])


# ---------------------------------------------------------------------------------- 4. risque de rupture
def onglet_risque_rupture(connexion, codes_pharmacies: tuple[str, ...], version: str) -> None:
    if not tables_presentes(connexion, TABLES_RISQUE_RUPTURE):
        return
    colonnes_choix = st.columns([2, 2, 1, 1])
    code_pharmacie = choisir_pharmacie(connexion, codes_pharmacies, version, "rupture_pharmacie", colonnes_choix[0])
    horizon = colonnes_choix[1].radio("Horizon", options=list(calculs.HORIZONS_RUPTURE),
                                      format_func=lambda jours: f"{jours} jours", horizontal=True, key="rupture_horizon")
    niveau = colonnes_choix[2].selectbox("Niveau", options=["tous", *graphiques.COULEURS_RISQUE], key="rupture_niveau")
    lignes_tuile = colonnes_choix[3].selectbox("Lignes de la tuile", options=[5, 8, 10, 20], key="rupture_tuile")
    risques = risques_rupture(connexion, version, code_pharmacie)
    compteurs = risques["compteurs"]
    if not compteurs:
        st.info("Pas de calcul de risque de rupture pour cette pharmacie : relancer la phase 2.")
        return
    # Seuls les produits encore en stock sont pris en compte : ceux déjà en rupture ne sont ni simulés ni affichés.
    st.caption(f"Calcul du {compteurs['date_calcul']:%d/%m/%Y} · {compteurs['produits_simules']} produits en stock "
               "simulés (1 000 scénarios chacun).")

    colonnes = st.columns(4)
    for colonne, jours in zip(colonnes[:3], calculs.HORIZONS_RUPTURE):
        colonne.metric(f"Rupture probable à {jours} jours", nombre(compteurs[f"rupture_probable_{jours}j"]),
                       help=f"{compteurs[f'a_surveiller_{jours}j']} à surveiller (probabilité de 20 à 50 %)")
    colonnes[3].metric("Produits simulés", nombre(compteurs["produits_simules"]), help="produits encore en stock")

    # Tuile de la V2 : les produits les plus à risque et leurs jours de stock restants.
    gauche, droite = st.columns([1, 2])
    with gauche:
        st.html(tuile.html_tuile(tuile.donnees_tuile_rupture(risques, horizon, lignes_tuile)))
    with droite:
        st.markdown("**Lire la tuile**")
        ecrire_points([
            "Chaque ligne : un produit encore en stock, du plus au moins risqué ; à égalité, le moins couvert d'abord.",
            "Chiffre à droite : **jours de stock restants** au rythme de vente actuel.",
            "Petite ligne grise : code du produit et **probabilité de rupture** à l'horizon choisi.",
            "Couleur : **probable** (50 % et plus), **à surveiller** (20 à 50 %), **faible** (moins de 20 %).",
            "Survol d'une ligne : stock, commandes en cours et risque.",
        ])

    produits = tableau_de_lignes(calculs.selection_tuile(risques["produits"], horizon, len(risques["produits"])))

    st.subheader("Produits")
    if niveau != "tous":
        produits = produits.filter(pl.col(f"risque_{horizon}j") == niveau)
    st.dataframe(produits.select("code_produit", "libelle", "categorie", "stock_actuel", "en_cours_fournisseur",
                                 "demande_moyenne_jour", "couverture_jours", f"risque_{horizon}j", "proba_rupture_15j",
                                 "proba_rupture_30j", "proba_rupture_60j", f"proba_sans_commande_{horizon}j",
                                 "jour_rupture_median"),
                 hide_index=True, width="stretch", column_config={
                     "code_produit": "Code", "libelle": "Produit", "categorie": "Catégorie", "stock_actuel": "Stock",
                     "en_cours_fournisseur": "En-cours",
                     "demande_moyenne_jour": st.column_config.NumberColumn("Demande / jour", format="%.2f"),
                     "couverture_jours": st.column_config.NumberColumn("Couverture (j)", format="%.1f"),
                     f"risque_{horizon}j": f"Risque à {horizon} j",
                     **{f"proba_rupture_{jours}j": st.column_config.ProgressColumn(f"{jours} j", format="percent",
                                                                                  min_value=0, max_value=1)
                        for jours in calculs.HORIZONS_RUPTURE},
                     f"proba_sans_commande_{horizon}j": st.column_config.NumberColumn(
                         f"Sans commande {horizon} j", format="percent", help="si plus aucune commande n'est passée"),
                     "jour_rupture_median": st.column_config.NumberColumn("1re rupture (jour)", format="j+%d")})
    st.caption(f"{len(produits)} produit(s).")
    st.download_button("Télécharger la liste (CSV pour Excel)", key="rupture_csv",
                       data=csv_pour_excel(tableau_de_lignes(risques["produits"])),
                       file_name=f"risques_rupture_{code_pharmacie}.csv", mime="text/csv")


# ---------------------------------------------------------------------------------- 5. prévision des ventes
def onglet_prevision(connexion, codes_pharmacies: tuple[str, ...], version: str) -> None:
    if not tables_presentes(connexion, TABLES_PREVISION):
        return
    gauche, droite = st.columns([2, 3])
    code_pharmacie = choisir_pharmacie(connexion, codes_pharmacies, version, "prevision_pharmacie", gauche)
    prevision = prevision_des_ventes(connexion, version, code_pharmacie)
    if not prevision["disponible"]:
        st.info("Pas de prévision pour cette pharmacie : il faut au moins 86 semaines de données "
                "(56 d'historique, 26 de test, 4 à prévoir).")
        return
    produits = tableau_de_lignes(prevision["produits"])
    semaines_prevues = prevision["semaines_prevues"]
    libelles = {"": "Tous les produits", **{code: f"{code} · {libelle}"
                                            for code, libelle in produits.select("code_produit", "libelle").iter_rows()}}
    produit_choisi = droite.selectbox("Produit du graphique (le plus demandé d'abord)", options=list(libelles),
                                      format_func=lambda code: libelles.get(code, code), key="prevision_produit")
    st.caption(f"Semaines du {semaines_prevues[0]:%d/%m/%Y} au {semaines_prevues[-1]:%d/%m/%Y} · "
               f"dernière semaine connue : {prevision['semaines_passees'][-1]:%d/%m/%Y} · {len(produits)} produits")

    evaluation = tableau_de_lignes(prevision["evaluation"])
    tous_horizons = evaluation.filter(pl.col("horizon") == "tous")
    erreur_modele = tous_horizons.filter(pl.col("methode") == calculs.METHODE_MODELE)["wape_pourcent"][0]
    meilleure_simple = tous_horizons.filter(pl.col("methode") != calculs.METHODE_MODELE)["wape_pourcent"].min()
    totaux = [sum(valeurs) for valeurs in zip(*produits["demande_prevue"])]
    colonnes = st.columns(6)
    for rang, (colonne, semaine, total) in enumerate(zip(colonnes, semaines_prevues, totaux), start=1):
        colonne.metric(f"S+{rang} · {semaine:%d/%m} (unités)", nombre(total), help="demande prévue, tous produits")
    colonnes[4].metric("Produits avec un manque", nombre(len(produits.filter(pl.col("manque_estime") > 0))),
                       help="stock + commandes en cours < demande prévue sur 4 semaines")
    colonnes[5].metric("Erreur du modèle (WAPE)", f"{nombre(erreur_modele, 1)} %",
                       delta=f"{nombre(erreur_modele - meilleure_simple, 1)} points vs meilleure méthode simple",
                       delta_color="inverse")

    st.subheader("Demande des 12 dernières semaines et des 4 semaines prévues")
    st.caption("Demande = ventes + ventes perdues pendant les ruptures.")
    if produit_choisi:
        ligne = produits.row(by_predicate=pl.col("code_produit") == produit_choisi, named=True)
        passe, prevu = ligne["demande_passee"], ligne["demande_prevue"]
    else:
        passe = [sum(valeurs) for valeurs in zip(*produits["demande_passee"])]
        prevu = totaux
    semaines = tableau_de_lignes(
        [{"semaine": semaine, "libelle": f"{semaine:%d/%m}", "demande": float(valeur), "periode": "Demande passée"}
         for semaine, valeur in zip(prevision["semaines_passees"], passe)]
        + [{"semaine": semaine, "libelle": f"S+{rang}", "demande": valeur, "periode": "Demande prévue"}
           for rang, (semaine, valeur) in enumerate(zip(semaines_prevues, prevu), start=1)])
    st.altair_chart(graphiques.demande_passee_et_prevue(semaines), width="stretch")

    st.subheader("Demande prévue par produit")
    st.caption("Manque estimé = demande prévue sur 4 semaines − stock − commandes en cours (indication simple, sans délai de livraison).")
    filtre_texte, filtre_categorie, filtre_manque = st.columns([3, 2, 2])
    texte = filtre_texte.text_input("Filtrer : code ou libellé", key="prevision_texte").strip().lower()
    categorie = filtre_categorie.selectbox("Catégorie", options=["toutes", *sorted(set(produits["categorie"]))], key="prevision_categorie")
    seulement_manque = filtre_manque.checkbox("Seulement les produits avec un manque", key="prevision_manque")
    # Une colonne par semaine prévue : S+1 est la première valeur de la liste demande_prevue.
    tableau = produits.with_columns(pl.col("demande_prevue").list.get(rang - 1).alias(f"S+{rang}")
                                    for rang in range(1, len(semaines_prevues) + 1))
    if texte:
        # literal=True : le texte tapé est cherché tel quel, ce n'est jamais une expression régulière.
        tableau = tableau.filter(pl.any_horizontal(
            pl.col("code_produit", "libelle").str.to_lowercase().str.contains(texte, literal=True)))
    if categorie != "toutes":
        tableau = tableau.filter(pl.col("categorie") == categorie)
    if seulement_manque:
        tableau = tableau.filter(pl.col("manque_estime") > 0)
    colonnes_semaines = [f"S+{rang}" for rang in range(1, len(semaines_prevues) + 1)]
    st.dataframe(tableau.select("code_produit", "libelle", "categorie", "moyenne_4_semaines", *colonnes_semaines,
                                "demande_prevue_4_semaines", "stock_fin", "en_cours_fournisseur", "manque_estime"),
                 hide_index=True, width="stretch", column_config={
                     "code_produit": "Code", "libelle": "Produit", "categorie": "Catégorie",
                     "moyenne_4_semaines": st.column_config.NumberColumn("Moyenne 4 sem.", format="%.1f"),
                     **{colonne: st.column_config.NumberColumn(colonne, format="%.1f") for colonne in colonnes_semaines},
                     "demande_prevue_4_semaines": st.column_config.NumberColumn("Total 4 sem.", format="%.1f"),
                     "stock_fin": "Stock", "en_cours_fournisseur": "En-cours", "manque_estime": "Manque estimé"})
    st.caption(f"{len(tableau)} produit(s), les plus demandés d'abord.")
    st.download_button("Télécharger la prévision (CSV pour Excel)", key="prevision_csv",
                       data=csv_pour_excel(tableau.drop("demande_passee", "demande_prevue")),
                       file_name=f"prevision_ventes_{code_pharmacie}.csv", mime="text/csv")

    gauche, droite = st.columns(2)
    with gauche:
        st.subheader("Qualité des prévisions")
        st.caption(f"Erreur mesurée du {evaluation['debut_test'][0]:%d/%m/%Y} au "
                   f"{evaluation['fin_test'][0]:%d/%m/%Y}, sur des semaines jamais vues par le modèle. "
                   "WAPE = erreur totale / volume total.")
        # Une ligne par méthode, une colonne par horizon (S+1 à S+4, puis tous).
        nom_de_colonne = (pl.when(pl.col("horizon") == "tous").then(pl.lit("WAPE tous (%)"))
                          .otherwise(pl.format("WAPE S+{} (%)", "horizon")))
        qualite = evaluation.sort("horizon").with_columns(nom_de_colonne.alias("nom_de_colonne")).pivot(
            on="nom_de_colonne", index="methode", values="wape_pourcent")
        biais = tous_horizons.select("methode", pl.col("biais_pourcent").alias("Biais (%)"))
        st.dataframe(qualite.join(biais, on="methode").sort("WAPE tous (%)").rename({"methode": "Méthode"}),
                     hide_index=True, width="stretch")
        ecrire_points([
            "Un modèle ne vaut que s'il fait mieux que des règles simples : **naïf** (dernière semaine), "
            "**moyenne 4 semaines**, **naïf saisonnier recalé** (l'an dernier × la tendance).",
            "**Modèle** : gradient boosting d'arbres (perte « poisson »), un par pharmacie.",
            "Les **mises en avant à venir** ne sont pas connues : elles sont supposées absentes.",
            "Biais > 0 : le modèle surestime ; < 0 : il sous-estime.",
        ])
    with droite:
        st.subheader("Erreur du modèle par catégorie")
        st.dataframe(tableau_de_lignes(prevision["categories"]), hide_index=True, width="stretch", column_config={
            "categorie": "Catégorie", "mae": st.column_config.NumberColumn("Erreur moyenne (unités)", format="%.2f"),
            "wape_pourcent": st.column_config.NumberColumn("WAPE (%)", format="%.1f"),
            "biais_pourcent": st.column_config.NumberColumn("Biais (%)", format="%+.1f")})
