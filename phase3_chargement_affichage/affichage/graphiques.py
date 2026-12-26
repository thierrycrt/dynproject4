"""Graphiques du tableau de bord (Altair).

Règles suivies :
  * une seule couleur quand il n'y a qu'une série ;
  * une échelle bleue (du clair au foncé) pour une intensité ;
  * une info-bulle au survol de chaque barre, point ou case ;
  * pas de double axe.
"""
from __future__ import annotations

import datetime as dt

import altair as alt
import polars as pl

# Palette de référence (couleurs testées pour le daltonisme), dans l'ordre d'utilisation.
COULEUR_PRINCIPALE = "#257de0"     # bleu
COULEUR_SECONDAIRE = "#f47230"     # orange
# Échelle divergente : bleu (en dessous de la moyenne), gris (moyenne), rouge (au-dessus).
ECHELLE_DIVERGENTE = ["#1b64be", "#84b9f3", "#efefef", "#f39a9b", "#c62f30"]
# Format des grands nombres sur les axes : 800k, 1,2M.
FORMAT_COMPACT = "~s"


def barres_horizontales(donnees: pl.DataFrame, colonne_valeur: str, colonne_libelle: str, titre_valeur: str,
                        format_axe: str = FORMAT_COMPACT, format_info: str = ",.0f",
                        infos: list[str] | None = None) -> alt.Chart:
    """Barres horizontales triées, avec info-bulle."""
    info_bulle = ([alt.Tooltip(colonne_libelle, title="")]
                  + [alt.Tooltip(colonne_valeur, title=titre_valeur, format=format_info)]
                  + [alt.Tooltip(colonne) for colonne in (infos or [])])
    return alt.Chart(donnees).mark_bar(cornerRadiusEnd=4, color=COULEUR_PRINCIPALE, size=16).encode(
        x=alt.X(colonne_valeur, title=titre_valeur, axis=alt.Axis(format=format_axe, grid=True)),
        # Toutes les étiquettes affichées, sans les couper trop court.
        y=alt.Y(colonne_libelle, title=None, sort="-x", axis=alt.Axis(labelLimit=220, labelOverlap=False)),
        tooltip=info_bulle,
    ).properties(height=max(120, 26 * len(donnees)))


def courbe_mensuelle(donnees: pl.DataFrame, colonne_valeur: str, titre_valeur: str, couleur: str = COULEUR_PRINCIPALE,
                     format_valeur: str = ",.0f", format_axe: str = FORMAT_COMPACT) -> alt.Chart:
    """Courbe par mois, avec un point au survol."""
    base = alt.Chart(donnees).encode(
        x=alt.X("mois:O", title=None, axis=alt.Axis(labelAngle=-45)),
        y=alt.Y(f"{colonne_valeur}:Q", title=titre_valeur, axis=alt.Axis(format=format_axe)),
    )
    ligne = base.mark_line(color=couleur, strokeWidth=2)
    points = base.mark_circle(color=couleur, size=64).encode(
        tooltip=[alt.Tooltip("mois:O", title="Mois"), alt.Tooltip(f"{colonne_valeur}:Q", title=titre_valeur,
                                                                   format=format_valeur)])
    return (ligne + points).properties(height=280)


def carte_saisonnalite(donnees: pl.DataFrame) -> alt.Chart:
    """Catégories × mois : rouge = mois plus fort que la moyenne, bleu = plus faible, gris = moyen."""
    noms_mois = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
    numero_vers_nom = dict(enumerate(noms_mois, start=1))
    donnees = donnees.with_columns(
        pl.col("numero_mois").replace_strict(numero_vers_nom, return_dtype=pl.String).alias("mois"))
    return alt.Chart(donnees).mark_rect(stroke="white", strokeWidth=2).encode(
        x=alt.X("mois:O", sort=noms_mois, title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("categorie:N", title=None, axis=alt.Axis(labelLimit=220)),
        color=alt.Color("indice_saisonnier:Q", title="Indice",
                        scale=alt.Scale(range=ECHELLE_DIVERGENTE, domainMid=1.0)),
        tooltip=[alt.Tooltip("categorie:N", title="Catégorie"), alt.Tooltip("mois:O", title="Mois"),
                 alt.Tooltip("indice_saisonnier:Q", title="Indice (1 = mois moyen)", format=".2f")],
    ).properties(height=30 * donnees["categorie"].n_unique())


def barres_effet(donnees: pl.DataFrame, colonne_libelle: str) -> alt.Chart:
    """Hausse des ventes due à la mise en avant, en % (effet ×1,8 = +80 %). Les barres partent de zéro."""
    donnees = donnees.with_columns(((pl.col("effet_moyen") - 1) * 100).round(0).alias("hausse_des_ventes_pourcent"))
    return barres_horizontales(donnees, "hausse_des_ventes_pourcent", colonne_libelle, "Hausse des ventes (%)",
                               format_axe=".0f", format_info=".0f",
                               infos=["effet_moyen", "nombre_diffusions", "ventes_supplementaires"])


# ---------------------------------------------------------------------------------- analyses reprises de la V2
# Couleurs de la V2 : semaines mises en avant en bleu foncé, autres semaines en bleu clair, référence en tirets.
COULEUR_MISE_EN_AVANT = "#2453c4"
COULEUR_HORS_MISE_EN_AVANT = "#cad7f1"
COULEUR_BANDE = "#fdeedd"
COULEUR_REFERENCE = "#a8442a"
COULEUR_REFERENCE_GRISE = "#dde1e7"
COULEUR_AUTRES = "#9aa1ab"     # produits ou emplacements au-delà des 8 couleurs
# Palette catégorielle (8 couleurs dans un ordre fixe), testée pour le daltonisme.
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
# Niveaux de risque de rupture (couleurs de la tuile de la V2).
COULEURS_RISQUE = {"probable": "#d9534f", "à surveiller": "#f0a33a", "faible": "#3fb6a8"}
UN_JOUR = dt.timedelta(days=1)


def debut_de_journee(colonne: str) -> pl.Expr:
    """Une date à minuit : le graphique l'affiche alors dans l'heure locale, sans décalage d'un jour."""
    return pl.col(colonne).cast(pl.Datetime)


def mois_avec_etoile() -> pl.Expr:
    """« 2025-03 », ou « 2025-03* » si le mois est coupé par la période."""
    return pl.when(pl.col("partiel")).then(pl.col("mois") + "*").otherwise(pl.col("mois"))


def ventes_par_semaine(semaines: pl.DataFrame, bandes: pl.DataFrame) -> alt.Chart:
    """Ventes de chaque semaine : bleu foncé pendant la mise en avant, bandes orange, référence en tirets.

    semaines : semaine, quantite_vendue, statut, reference, rupture, ventes_perdues (calculs.fiche_produit).
    """
    semaines = semaines.with_columns(
        debut_de_journee("semaine"),
        (debut_de_journee("semaine") + 5 * UN_JOUR).alias("fin_barre"),      # 2 jours de vide entre deux barres
        pl.when(pl.col("statut") == "diffusee").then(pl.lit("Semaine mise en avant"))
        .otherwise(pl.lit("Hors mise en avant")).alias("periode"),
    )
    axe_x = alt.X("semaine:T", title=None, axis=alt.Axis(format="%b %y", labelAngle=0, tickCount="month"))
    info_bulle = [alt.Tooltip("semaine:T", title="Semaine du", format="%d/%m/%Y"),
                  alt.Tooltip("quantite_vendue:Q", title="Unités vendues"),
                  alt.Tooltip("reference:Q", title="Référence sans mise en avant", format=".1f"),
                  alt.Tooltip("periode:N", title="Période"), alt.Tooltip("ventes_perdues:Q", title="Ventes perdues (rupture)")]
    barres = alt.Chart(semaines).mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
        # Barre posée sur zéro (y2) : avec un début et une fin de semaine, la hauteur doit être donnée en entier.
        x=axe_x, x2="fin_barre:T",
        y=alt.Y("quantite_vendue:Q", title="Unités vendues"), y2=alt.datum(0),
        color=alt.Color("periode:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=["Semaine mise en avant", "Hors mise en avant"],
                                        range=[COULEUR_MISE_EN_AVANT, COULEUR_HORS_MISE_EN_AVANT])),
        tooltip=info_bulle)
    reference = alt.Chart(semaines.drop_nulls("reference")).mark_rule(
        color=COULEUR_REFERENCE, strokeWidth=2, strokeDash=[3, 3]).encode(x=axe_x, x2="fin_barre:T", y="reference:Q",
                                                                            tooltip=info_bulle)
    couches = [barres, reference]
    if not bandes.is_empty():
        etiquettes_des_bandes = ["" if ecart is None else f"{ecart:+.0f} %" for ecart in bandes["ecart_pourcent"]]
        bandes = bandes.with_columns(debut_de_journee("debut") - UN_JOUR, debut_de_journee("fin") + 6 * UN_JOUR,
                                     pl.Series("etiquette", etiquettes_des_bandes))
        fond = alt.Chart(bandes).mark_rect(color=COULEUR_BANDE, stroke="#e8913f", strokeOpacity=0.5).encode(
            x="debut:T", x2="fin:T",
            tooltip=[alt.Tooltip("debut:T", title="Mise en avant du", format="%d/%m/%Y"),
                     alt.Tooltip("etiquette:N", title="Écart à la référence")])
        etiquettes = alt.Chart(bandes).mark_text(dy=-6, fontWeight="bold", color="#b4541a").encode(
            x=alt.X("milieu:T"), y=alt.value(8), text="etiquette:N").transform_calculate(
            milieu="(toDate(datum.debut) + toDate(datum.fin)) / 2")
        couches = [fond, *couches, etiquettes]
    return alt.layer(*couches).properties(height=340)


def ventes_par_mois_avec_et_sans(mois: pl.DataFrame) -> alt.Chart:
    """Unités par mois : semaines mises en avant (bleu foncé) empilées sur les autres semaines (bleu clair)."""
    mois = mois.with_columns(mois_avec_etoile().alias("libelle"))
    longues = pl.concat([
        mois.with_columns(pl.lit("Semaines sans mise en avant").alias("periode"),
                          (pl.col("quantite_totale") - pl.col("quantite_avec_diffusion")).alias("unites"),
                          pl.lit(0).alias("ordre")),
        mois.with_columns(pl.lit("Semaines mises en avant").alias("periode"),
                          pl.col("quantite_avec_diffusion").alias("unites"), pl.lit(1).alias("ordre"))])
    return alt.Chart(longues).mark_bar().encode(
        x=alt.X("libelle:O", title=None, sort=list(mois["libelle"]), axis=alt.Axis(labelAngle=-45)),
        y=alt.Y("unites:Q", title="Unités vendues", stack="zero"),
        color=alt.Color("periode:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=["Semaines sans mise en avant", "Semaines mises en avant"],
                                        range=[COULEUR_HORS_MISE_EN_AVANT, COULEUR_MISE_EN_AVANT])),
        order="ordre:Q",
        tooltip=[alt.Tooltip("mois:O", title="Mois"), alt.Tooltip("periode:N", title="Période"),
                 alt.Tooltip("unites:Q", title="Unités"), alt.Tooltip("montant_ttc:Q", title="CA TTC du mois", format=",.0f")],
    ).properties(height=300)


def vendu_et_reference_par_produit(par_produit: pl.DataFrame, couleurs: dict[str, str]) -> alt.Chart:
    """Pour chaque produit passé sur l'emplacement : unités vendues (couleur du produit) et référence (gris)."""
    couleur_du_produit = pl.col("code_produit").replace_strict(couleurs, default=None, return_dtype=pl.String)
    longues = pl.concat([
        par_produit.with_columns(pl.lit("Vendu sur l'emplacement").alias("serie"),
                                 pl.col("quantite_vendue").cast(pl.Float64).alias("unites"),
                                 couleur_du_produit.alias("couleur")),
        par_produit.with_columns(pl.lit("Référence sans mise en avant").alias("serie"),
                                 pl.col("reference").cast(pl.Float64).alias("unites"),
                                 pl.lit(COULEUR_REFERENCE_GRISE).alias("couleur"))])
    return alt.Chart(longues).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        x=alt.X("code_produit:N", title=None, sort=list(par_produit["code_produit"]), axis=alt.Axis(labelAngle=-45)),
        xOffset=alt.XOffset("serie:N", sort=["Vendu sur l'emplacement", "Référence sans mise en avant"]),
        y=alt.Y("unites:Q", title="Unités"),
        color=alt.Color("couleur:N", scale=None),
        tooltip=[alt.Tooltip("libelle:N", title="Produit"), alt.Tooltip("serie:N", title=""),
                 alt.Tooltip("unites:Q", title="Unités", format=",.1f"),
                 alt.Tooltip("ecart_reference_pourcent:Q", title="Écart corrigé (%)"),
                 alt.Tooltip("nombre_semaines:Q", title="Semaines sur l'emplacement")],
    ).properties(height=320)


def occupation_par_semaine(lignes: pl.DataFrame, references: pl.DataFrame, couleurs: dict[str, str]) -> alt.Chart:
    """Unités vendues par les produits présents sur l'emplacement, empilées semaine par semaine.

    lignes : semaine, code_produit, libelle, quantite_vendue, rupture ; references : semaine, reference.
    """
    fin_de_barre = (debut_de_journee("semaine") + 5 * UN_JOUR).alias("fin_barre")
    # Empilement calculé ici : haut = cumul des produits de la semaine, bas = haut − ventes du produit.
    lignes = lignes.with_columns(
        debut_de_journee("semaine"), fin_de_barre,
        pl.col("code_produit").replace_strict(couleurs, default=COULEUR_AUTRES, return_dtype=pl.String).alias("couleur"),
        pl.col("quantite_vendue").cum_sum().over("semaine").alias("haut"),
    ).with_columns((pl.col("haut") - pl.col("quantite_vendue")).alias("bas"))
    axe_x = alt.X("semaine:T", title=None, axis=alt.Axis(format="%b %y", labelAngle=0, tickCount="month"))
    barres = alt.Chart(lignes).mark_bar(stroke="white", strokeWidth=1).encode(
        x=axe_x, x2="fin_barre:T", y=alt.Y("haut:Q", title="Unités vendues"), y2="bas:Q",
        color=alt.Color("couleur:N", scale=None),
        tooltip=[alt.Tooltip("semaine:T", title="Semaine du", format="%d/%m/%Y"), alt.Tooltip("libelle:N", title="Produit"),
                 alt.Tooltip("quantite_vendue:Q", title="Unités"), alt.Tooltip("rupture:N", title="Rupture")])
    references = references.drop_nulls("reference").with_columns(debut_de_journee("semaine"), fin_de_barre)
    reference = alt.Chart(references).mark_rule(color=COULEUR_REFERENCE, strokeWidth=2, strokeDash=[3, 3]).encode(
        x=axe_x, x2="fin_barre:T", y="reference:Q",
        tooltip=[alt.Tooltip("semaine:T", title="Semaine du", format="%d/%m/%Y"),
                 alt.Tooltip("reference:Q", title="Référence sans mise en avant", format=".1f")])
    return alt.layer(barres, reference).properties(height=320)


def ca_additionnel_par_mois(mensuel: pl.DataFrame, couleurs: dict[str, str]) -> alt.Chart:
    """CA additionnel de chaque mois, empilé par emplacement (les gains négatifs passent sous zéro).

    mensuel : mois, partiel, code_emplacement, montant_additionnel.
    """
    ordre = list(couleurs) + ["Autres emplacements"]
    a_sa_couleur = pl.col("code_emplacement").is_in(list(couleurs))
    mensuel = mensuel.with_columns(
        pl.when(a_sa_couleur).then(pl.col("code_emplacement")).otherwise(pl.lit("Autres emplacements")).alias("serie"),
        mois_avec_etoile().alias("libelle"))
    presentes = [serie for serie in ordre if serie in set(mensuel["serie"])]
    return alt.Chart(mensuel).mark_bar().encode(
        x=alt.X("libelle:O", title=None, sort=list(dict.fromkeys(mensuel["libelle"])), axis=alt.Axis(labelAngle=-45)),
        y=alt.Y("sum(montant_additionnel):Q", title="CA additionnel (€)", stack="zero"),
        color=alt.Color("serie:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=presentes,
                                        range=[couleurs.get(serie, COULEUR_AUTRES) for serie in presentes])),
        tooltip=[alt.Tooltip("mois:O", title="Mois"), alt.Tooltip("serie:N", title="Emplacement"),
                 alt.Tooltip("sum(montant_additionnel):Q", title="CA additionnel (€)", format=",.0f")],
    ).properties(height=320)


def demande_passee_et_prevue(semaines: pl.DataFrame) -> alt.Chart:
    """Demande des dernières semaines (bleu clair) puis des 4 semaines prévues (bleu foncé).

    semaines : semaine, libelle (« 06/10 » ou « S+1 »), demande, periode (« Demande passée » ou « Demande prévue »).
    """
    barres = alt.Chart(semaines).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        x=alt.X("libelle:O", title=None, sort=list(semaines["libelle"]), axis=alt.Axis(labelAngle=0)),
        y=alt.Y("demande:Q", title="Demande (unités)"),
        color=alt.Color("periode:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=["Demande passée", "Demande prévue"], range=["#9fb6e6", COULEUR_MISE_EN_AVANT])),
        tooltip=[alt.Tooltip("semaine:T", title="Semaine du", format="%d/%m/%Y"), alt.Tooltip("periode:N", title=""),
                 alt.Tooltip("demande:Q", title="Unités", format=",.1f")])
    valeurs = barres.mark_text(dy=-6, fontSize=10, color="#6b7280").encode(
        text=alt.Text("demande:Q", format=",.0f"), color=alt.value("#6b7280"))
    return alt.layer(barres, valeurs).properties(height=320)
