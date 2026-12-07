"""
Page Inférence : section de l'espace de travail (rôle user).

Permet, pour un modèle entraîné, de calculer le seuil optimisé (sur le CSV
train) puis de mesurer ses performances sur le CSV test. Les calculs sont
exécutés par le service de calcul (le worker) : la page ne fait que les
demander et afficher leur avancement. Ce fichier ne fait qu'assembler la page :
l'interface est dans ui/inference/ et la logique métier dans
modules/apprentissage/gestion_evaluation.py.
"""

import streamlit as st

from modules.comptes.auth import require_role
from ui.apprentissage.etape4_lancement import section_serveur
from ui.apprentissage.styles import css_cartes_gpu
from ui.inference.analyse_patch import section_analyse_patch
from ui.inference.suivi_calcul import carte_calcul, choisir_modele
from ui.sidebar import render_sidebar
from ui.topnav import configurer_page, render_topnav


def main():
    """Assemble l'en-tête commun, le choix du modèle, le GPU, les deux cartes de calcul et l'analyse d'un patch."""
    # Configuration de la page (doit être la première commande Streamlit).
    configurer_page("Inférence")

    # En-tête, contrôle d'accès (rôle user) et menu latéral.
    render_topnav("Mon Espace")
    require_role("user")
    render_sidebar("Inférence")

    st.title("Inférence")
    st.write(
        "Choisissez un modèle entraîné, calculez son seuil, puis mesurez "
        "ses performances sur le dataset test."
    )

    modele = choisir_modele()
    if modele is None:
        return

    # Style des cartes GPU, puis choix du GPU (le même que pour l'entraînement)
    st.markdown(css_cartes_gpu(), unsafe_allow_html=True)
    st.divider()
    section_serveur(situation="lancement_evaluation", action="le calcul")

    # Les deux calculs, côte à côte
    st.divider()
    gauche, droite = st.columns(2)
    with gauche:
        carte_calcul(modele["run_id"], "seuil")
    with droite:
        carte_calcul(modele["run_id"], "test")

    # Analyse d'un patch avec l'API d'inférence
    section_analyse_patch(modele)


main()