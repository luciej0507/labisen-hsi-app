"""Interface de la page Inférence : analyse d'un patch avec l'API d'inférence.

Les appels à l'API sont dans modules/api_client.py. Cette section affiche :
  - l'état de l'API ;
  - le seuil et les métriques du test, lus par l'API dans MLflow ;
  - l'analyse d'un patch choisi : score, décision, image et carte d'anomalie.
"""

import numpy as np
import streamlit as st

from modules import api_client
from modules.api_client import ErreurApi


def vers_image(tableau):
    """Met les valeurs d'un tableau entre 0 et 1, pour pouvoir l'afficher comme une image."""
    valeurs = np.array(tableau, dtype=float)
    ecart = valeurs.max() - valeurs.min()
    if ecart == 0:
        return np.zeros_like(valeurs)
    return (valeurs - valeurs.min()) / ecart


def afficher_evaluation(run_id, utilisateur):
    """Affiche le seuil et les métriques du test, lus par l'API."""
    try:
        evaluation = api_client.lire_evaluation(run_id, utilisateur)
    except ErreurApi as erreur:
        st.error(str(erreur))
        return False

    seuil = evaluation["seuil"]
    test = evaluation["test"]
    if seuil is None:
        st.info("Le seuil de ce modèle n'est pas encore calculé : lancez d'abord la carte 1.")
        return False

    colonnes = st.columns(3)
    colonnes[0].metric("Seuil", f"{seuil['seuil']:.4f}", border=True)
    if test is not None:
        colonnes[1].metric("F1 (test)", f"{test['f1']:.4f}", border=True)
        colonnes[2].metric("AUC (test)", f"{test['auc']:.4f}", border=True)
    else:
        st.caption("Le test n'est pas encore fait : seul le seuil est disponible.")
    return True


def afficher_resultat(resultat):
    """Affiche le résultat de l'analyse d'un patch."""
    vrai = "ANORMAL" if resultat["label_reel"] > 0 else "NORMAL"
    colonnes = st.columns(3)
    colonnes[0].metric("Score", f"{resultat['score']:.4f}", border=True)
    colonnes[1].metric("Décision du modèle", resultat["prediction"], border=True)
    colonnes[2].metric("Vrai label", vrai, border=True)

    if resultat["correct"]:
        st.success("Le modèle a vu juste sur ce patch.")
    else:
        st.error("Le modèle s'est trompé sur ce patch.")
    st.caption(
        f"Score comparé au seuil {resultat['seuil']:.4f} : le patch est anormal "
        f"si le score est supérieur ou égal. Patch {resultat['index']} sur {resultat['nb_patches']}."
    )

    gauche, droite = st.columns(2)
    gauche.image(vers_image(resultat["image"]), caption="Patch (premier canal)", clamp=True)
    droite.image(vers_image(resultat["carte_anomalie"]), caption="Carte d'anomalie", clamp=True)


def section_analyse_patch(modele):
    """Affiche la section complète, pour le modèle choisi (un dictionnaire de lister_modeles)."""
    st.divider()
    st.subheader("Analyse d'un patch")
    st.caption(
        "Cette section passe par l'API d'inférence : elle utilise le seuil du modèle "
        "et le CSV test du dataset (100 % du CSV)."
    )

    if not api_client.api_disponible():
        st.error("L'API d'inférence ne répond pas. Prévenez l'administrateur.")
        return

    run_id = modele["run_id"]
    utilisateur = st.session_state.get("username")

    # Sans seuil, on ne peut pas analyser un patch
    if not afficher_evaluation(run_id, utilisateur):
        return

    index = st.number_input("Numéro du patch dans le CSV test", min_value=0, step=1, value=0)
    cle = f"inf_patch_{run_id}"

    if st.button("Analyser ce patch", type="primary"):
        try:
            with st.spinner("Calcul en cours (le premier appel charge le modèle, c'est plus long)..."):
                st.session_state[cle] = api_client.predire_patch(
                    utilisateur, run_id, modele["dataset_chemin"],
                    modele["format_patches"], int(index),
                )
        except ErreurApi as erreur:
            st.session_state.pop(cle, None)
            st.error(str(erreur))

    # Le dernier résultat reste affiché tant qu'on ne relance pas l'analyse
    if cle in st.session_state:
        afficher_resultat(st.session_state[cle])
