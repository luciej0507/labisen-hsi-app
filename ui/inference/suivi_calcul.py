"""Interface de la page Inférence : choix du modèle et deux cartes de calcul.

Logique métier dans modules/apprentissage/gestion_evaluation.py.

Deux calculs, lancés séparément, chacun dans sa carte :
  1. le seuil, calculé sur le CSV val ;
  2. le test : les métriques sur le CSV test, avec ce seuil.

Les calculs sont faits par l'API, sur le processeur : il n'y a pas de GPU à choisir.
Chaque carte affiche l'état du calcul, sa progression, son résultat et son
journal. Tant qu'un calcul est actif, la carte se rafraîchit toute seule.
"""

import streamlit as st

from modules.accueil_user import formater_date
from modules.api_client import ErreurApi, lire_figure
from modules.apprentissage.etape_lancement_suivi import url_mlflow
from modules.apprentissage.etape_parametrage import FRACTIONS
from modules.apprentissage.gestion_evaluation import (
    ETAPE_SEUIL,
    ETAPE_TEST,
    FRACTION_TEST_PAR_DEFAUT,
    demander_arret_calcul,
    demander_calcul,
    etat_de_l_evaluation,
    libelle_modele,
    lignes_resultat,
    lire_derniere_reussite,
    lire_evaluation,
    lire_journal,
    lister_modeles,
)

# Délai (en secondes) entre deux rafraîchissements d'une carte active
INTERVALLE_SUIVI = 2

# Texte et couleur du badge pour chaque état du calcul
LIBELLES_ETAT = {
    "en_attente": ("En attente", "orange"),
    "demarrage": ("Démarrage", "orange"),
    "en_cours": ("En cours", "blue"),
    "termine": ("Terminé", "green"),
    "arrete": ("Arrêté", "gray"),
    "erreur": ("Erreur", "red"),
}

# Textes propres à chaque étape
TITRES = {
    ETAPE_SEUIL: "1. Calcul du seuil",
    ETAPE_TEST: "2. Test sur le dataset test",
}
EXPLICATIONS = {
    ETAPE_SEUIL: (
        "Le modèle est appliqué au CSV val. Le seuil retenu est celui qui "
        "donne le meilleur F1 : au dessus, un patch est déclaré anormal."
    ),
    ETAPE_TEST: (
        "Le modèle est appliqué au CSV test, puis les métriques (accuracy, "
        "F1, AUC...) sont calculées avec le dernier seuil calculé."
    ),
}
BOUTONS = {
    ETAPE_SEUIL: ("Lancer le calcul du seuil", "Recalculer le seuil"),
    ETAPE_TEST: ("Lancer le test", "Relancer le test"),
}


# ---------------------------------------------------------------------------
# Choix du modèle
# ---------------------------------------------------------------------------

def choisir_modele():
    """
    Affiche la liste des modèles de l'utilisateur et renvoie le modèle choisi
    (un dictionnaire de lister_modeles), ou None s'il n'y en a aucun.
    """
    modeles = lister_modeles(st.session_state.get("username"))
    if not modeles:
        st.info(
            "Aucun modèle à évaluer pour le moment. Les modèles apparaissent ici "
            "une fois un entraînement terminé, ou arrêté après au moins une époque."
        )
        return None

    # On liste les identifiants de run, et on retrouve le texte et le modèle
    # à partir de l'identifiant
    par_id = {modele["run_id"]: modele for modele in modeles}
    run_id = st.selectbox(
        "Modèle à évaluer",
        list(par_id),
        format_func=lambda identifiant: libelle_modele(par_id[identifiant]),
        key="inf_modele",
    )
    modele = par_id[run_id]

    # Lien vers le run dans MLflow (les chiffres et les figures y sont enregistrés)
    st.link_button(
        "Ouvrir ce run dans MLflow",
        url_mlflow({"run_id": run_id, "experiment_id": modele["experiment_id"]}),
    )
    return modele


# ---------------------------------------------------------------------------
# Une carte de calcul (seuil ou test)
# ---------------------------------------------------------------------------

def messages_etat(evaluation, etat, actif):
    """Affiche les messages utiles : démarrage, arrêt, erreur."""
    if etat == "demarrage":
        st.info("Démarrage : chargement des bibliothèques, des données et du modèle...")
    elif etat == "arrete":
        st.warning("Calcul arrêté à votre demande.")
    elif etat == "erreur":
        message = evaluation["statut"].get("message") or (
            "Le processus s'est arrêté de façon inattendue. Consultez le journal."
        )
        st.error(f"Calcul en erreur : {message}")

    if actif and evaluation["arret_demande"]:
        st.info("Arrêt demandé : le calcul s'arrête, cela peut prendre quelques secondes.")


def barre_progression(statut):
    """Barre de progression : nombre de patches traités sur le total."""
    total = statut.get("total")
    if not total:
        return
    traites = statut.get("traites", 0)
    st.progress(min(traites / total, 1.0), text=f"{traites} / {total} patches")


@st.cache_data(show_spinner=False, max_entries=20)
def charger_figure(utilisateur, run_id, etape, date_calcul):
    """
    Demande à l'API l'image de la figure d'une étape (octets PNG).

    La date du calcul fait partie de la clé du cache : après un nouveau calcul,
    l'image est redemandée. Une erreur de l'API n'est pas mise en cache.
    """
    return lire_figure(utilisateur, run_id, etape)


def afficher_figure(run_id, etape, reussite):
    """Affiche la figure du dernier calcul réussi : répartition des scores (seuil) ou courbes (test)."""
    with st.expander("Figure", expanded=True):
        try:
            image = charger_figure(
                st.session_state.get("username"), run_id, etape, reussite["termine_le"]
            )
        except ErreurApi as erreur:
            st.caption(f"Figure indisponible : {erreur}")
        else:
            st.image(image, width="stretch")


def afficher_resultat(run_id, etape, reussite):
    """Affiche les chiffres et la figure du dernier calcul réussi, avec sa date."""
    if reussite is None:
        st.caption("Aucun résultat pour le moment.")
        return

    resultat = reussite["statut"].get("resultat")
    st.markdown("**Dernier résultat**")
    st.caption(f"Calculé le {formater_date(reussite['termine_le'])}")

    # Un seuil au plus bas déclare tous les patches anormaux : il ne sert à rien
    if etape == ETAPE_SEUIL and resultat and resultat.get("degenere"):
        st.warning(
            "Le seuil trouvé est au plus bas : tous les patches sont déclarés "
            "anormaux. Le modèle sépare mal les patches normaux et anormaux."
        )

    lignes = lignes_resultat(etape, resultat)
    if etape == ETAPE_TEST:
        # Test : un bandeau de chiffres clés
        colonnes = st.columns(3)
        for colonne, (nom, valeur) in zip(colonnes, lignes[1:4]):
            colonne.metric(nom, valeur, border=True)
    # Dans tous les cas, la liste complète
    st.markdown("  \n".join(f":gray[{nom}] : **{valeur}**" for nom, valeur in lignes))

    # Matrice de confusion du test
    if etape == ETAPE_TEST and resultat:
        st.caption(
            f"Vrais positifs : {resultat['vp']} | Faux positifs : {resultat['fp']} | "
            f"Vrais négatifs : {resultat['vn']} | Faux négatifs : {resultat['fn']}"
        )

    afficher_figure(run_id, etape, reussite)


def boutons(run_id, etape, evaluation, actif, reussite_seuil):
    """Affiche le bouton de lancement (ou d'arrêt si le calcul est actif)."""
    if actif:
        # Une fois l'arrêt demandé, le bouton n'a plus lieu d'être
        if not evaluation["arret_demande"]:
            if st.button("Arrêter le calcul", key=f"inf_arret_{etape}"):
                try:
                    demander_arret_calcul(run_id, etape, st.session_state.get("username"))
                except ErreurApi as erreur:
                    st.error(str(erreur))
                else:
                    st.rerun()
        return

    # Le test a besoin du seuil : il faut d'abord le calculer
    fraction = FRACTION_TEST_PAR_DEFAUT
    if etape == ETAPE_TEST:
        fraction = st.selectbox(
            "Part du CSV test utilisée (%)",
            FRACTIONS,
            index=FRACTIONS.index(FRACTION_TEST_PAR_DEFAUT),
            key="inf_fraction",
        )
        if reussite_seuil is None:
            st.caption("Calculez d'abord le seuil (carte 1) pour pouvoir lancer le test.")

    bloque = etape == ETAPE_TEST and reussite_seuil is None
    deja_fait = evaluation is not None and evaluation["etat_job"] == "termine"
    texte = BOUTONS[etape][1 if deja_fait else 0]

    if st.button(texte, key=f"inf_lancer_{etape}", type="primary", disabled=bloque):
        try:
            demander_calcul(
                run_id, etape, st.session_state.get("username"), fraction_test=fraction,
            )
        except (ValueError, ErreurApi) as erreur:
            st.error(f"Impossible de lancer le calcul : {erreur}")
        else:
            # Rechargement de toute la page : la carte se met à se rafraîchir toute seule
            st.rerun()


def contenu_carte(run_id, etape, etait_actif):
    """
    Contenu d'une carte de calcul. Cette fonction est un fragment : tant que
    le calcul est actif, elle se relance toute seule sans recharger la page.
    """
    evaluation = lire_evaluation(run_id, etape)
    etat = etat_de_l_evaluation(evaluation) if evaluation else None
    actif = bool(evaluation and evaluation["vivant"])

    # Le calcul vient de se terminer : on recharge toute la page, ce qui arrête
    # le rafraîchissement automatique et met à jour l'autre carte
    if etait_actif and not actif:
        st.rerun()

    st.markdown(f"**{TITRES[etape]}**")
    st.caption(EXPLICATIONS[etape])

    if etat is not None:
        libelle, couleur = LIBELLES_ETAT[etat]
        st.badge(libelle, color=couleur)
        messages_etat(evaluation, etat, actif)
        if etat == "en_cours":
            barre_progression(evaluation["statut"])

    # Le dernier bon résultat reste affiché même si un nouveau calcul échoue
    afficher_resultat(run_id, etape, lire_derniere_reussite(run_id, etape))

    reussite_seuil = lire_derniere_reussite(run_id, ETAPE_SEUIL)
    boutons(run_id, etape, evaluation, actif, reussite_seuil)

    if evaluation is not None:
        with st.expander("Journal"):
            journal = lire_journal(evaluation["dossier"])
            st.code(journal or "Aucune sortie pour le moment.", language=None)


def carte_calcul(run_id, etape):
    """Affiche la carte d'une étape, avec rafraîchissement automatique si le calcul est actif."""
    evaluation = lire_evaluation(run_id, etape)
    etait_actif = bool(evaluation and evaluation["vivant"])

    # Rafraîchissement automatique seulement tant que le calcul est actif
    fragment = st.fragment(run_every=INTERVALLE_SUIVI if etait_actif else None)(
        contenu_carte
    )
    with st.container(border=True):
        fragment(run_id, etape, etait_actif)