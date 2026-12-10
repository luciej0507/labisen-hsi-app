"""Interface de la page Inférence : analyse d'un cube entier (carte 3).

Logique métier dans modules/apprentissage/gestion_inference_cube.py.

Le modèle est appliqué à tous les patches d'un cube choisi par l'utilisateur,
puis les zones déclarées anormales sont superposées à la photo RGB du cube.

Le calcul est fait par l'API, sur le processeur. La carte affiche l'état du
calcul, sa progression, son résultat, la carte et le journal. Tant que le
calcul est actif, la carte se rafraîchit toute seule (comme les cartes 1 et 2).
"""

import streamlit as st

from modules.accueil_user import formater_date
from modules.api_client import ErreurApi
from modules.apprentissage.gestion_evaluation import (
    ETAPE_SEUIL,
    etat_de_l_evaluation,
    lire_derniere_reussite,
    lire_journal,
)
from modules.apprentissage.gestion_inference_cube import (
    NOM_JOURNAL_CUBE,
    SPLITS,
    demander_analyse,
    demander_arret_analyse,
    description_carte,
    format_gere,
    legende_carte,
    lignes_metriques_cube,
    lignes_resultat_cube,
    lire_carte,
    lire_derniere_reussite_cube,
    lire_inference_cube,
    lister_cubes_disponibles,
    nom_fichier_carte,
    un_calcul_tourne,
)
from modules.jobs import get_jobs_collection
from ui.inference.suivi_calcul import (
    INTERVALLE_SUIVI,
    LIBELLES_ETAT,
    barre_progression,
    messages_etat,
)

TITRE = "3. Analyse d'un cube"

EXPLICATION = (
    "Le modèle est appliqué à tous les patches d'un cube, puis les zones "
    "déclarées anormales sont superposées à la photo RGB du cube."
)

# Note qui prévient l'utilisateur des limites de cette analyse
NOTE = """
**À savoir avant de lancer l'analyse**
- Le cube est découpé en patches d'**une seule ligne**, **sans recouvrement** : chaque ligne du cube est jugée séparément. La carte peut donc être rayée (une ligne déclarée anormale à côté d'une ligne normale).
- Un patch est déclaré anormal si son score atteint le seuil du modèle (carte 1).
- Les colonnes qui ne forment pas un patch complet sur le bord droit du cube ne sont pas analysées : elles sont grisées sur la carte.
- Le calcul dure plusieurs minutes, et un seul calcul (seuil, test ou cube) peut tourner à la fois sur le serveur.
"""


# ---------------------------------------------------------------------------
# Appels à l'API gardés en mémoire
# ---------------------------------------------------------------------------

@st.cache_data(show_spinner=False, ttl=60)
def charger_cubes(utilisateur, run_id, split):
    """
    Demande à l'API la liste des cubes d'un split (gardée une minute : la page
    se recharge souvent). Une erreur de l'API n'est pas mise en mémoire.
    """
    return lister_cubes_disponibles(run_id, split, utilisateur)


@st.cache_data(show_spinner=False, max_entries=10)
def charger_carte(utilisateur, run_id, date_calcul):
    """
    Demande à l'API l'image de la carte (octets PNG).

    La date du calcul fait partie de la clé du cache : après un nouveau calcul,
    l'image est redemandée.
    """
    return lire_carte(run_id, utilisateur)


# ---------------------------------------------------------------------------
# Choix du cube et lancement
# ---------------------------------------------------------------------------

def choisir_cube(run_id, utilisateur):
    """
    Affiche le choix du split et du cube. Renvoie (split, nom du cube), le nom
    valant None s'il n'y a aucun cube à proposer.
    """
    colonnes = st.columns(2)
    split = colonnes[0].selectbox(
        "Split", SPLITS, format_func=str.capitalize, key=f"inf_cube_split_{run_id}"
    )

    try:
        cubes = charger_cubes(utilisateur, run_id, split)
    except ErreurApi as erreur:
        st.error(f"Liste des cubes indisponible : {erreur}")
        return split, None

    if not cubes:
        colonnes[1].caption(f"Aucun cube dans le split {split} de ce dataset.")
        return split, None

    # La clé contient le split : changer de split remet le choix à zéro
    nom_cube = colonnes[1].selectbox("Cube", cubes, key=f"inf_cube_nom_{run_id}_{split}")
    return split, nom_cube


def raison_de_blocage(modele):
    """
    Renvoie le texte qui explique pourquoi l'analyse ne peut pas être lancée,
    ou None si elle peut l'être.
    """
    gere, raison = format_gere(modele["format_patches"])
    if not gere:
        return raison
    if lire_derniere_reussite(modele["run_id"], ETAPE_SEUIL) is None:
        return "Calculez d'abord le seuil (carte 1) pour pouvoir analyser un cube."
    if un_calcul_tourne(get_jobs_collection()):
        return "Un calcul (seuil, test ou cube) est en cours sur le serveur : attendez sa fin."
    return None


def boutons(modele, utilisateur, evaluation, actif):
    """Affiche le choix du cube et le bouton de lancement (ou le bouton d'arrêt si le calcul est actif)."""
    run_id = modele["run_id"]

    if actif:
        st.caption(f"Analyse en cours : {evaluation['nom_cube']} (split {evaluation['split']}).")
        # Une fois l'arrêt demandé, le bouton n'a plus lieu d'être
        if not evaluation["arret_demande"]:
            if st.button("Arrêter le calcul", key=f"inf_cube_arret_{run_id}"):
                try:
                    demander_arret_analyse(run_id, utilisateur)
                except ErreurApi as erreur:
                    st.error(str(erreur))
                else:
                    st.rerun()
        return

    split, nom_cube = choisir_cube(run_id, utilisateur)

    raison = raison_de_blocage(modele)
    if raison:
        st.caption(raison)

    deja_fait = evaluation is not None and evaluation["etat_job"] == "termine"
    texte = "Analyser un autre cube" if deja_fait else "Analyser ce cube"
    bloque = raison is not None or nom_cube is None

    if st.button(texte, key=f"inf_cube_lancer_{run_id}", type="primary", disabled=bloque):
        try:
            demander_analyse(run_id, split, nom_cube, utilisateur)
        except (ValueError, ErreurApi) as erreur:
            st.error(f"Impossible de lancer le calcul : {erreur}")
        else:
            # Rechargement de toute la page : la carte se met à se rafraîchir toute seule
            st.rerun()


# ---------------------------------------------------------------------------
# Résultat
# ---------------------------------------------------------------------------

def afficher_carte(run_id, utilisateur, reussite, resultat):
    """Affiche l'image du dernier cube analysé, sa légende en texte et un bouton de téléchargement."""
    try:
        image = charger_carte(utilisateur, run_id, reussite["termine_le"])
    except ErreurApi as erreur:
        st.caption(f"Carte indisponible : {erreur}")
        return

    st.image(image, caption=description_carte(reussite["nom_cube"], resultat), width="stretch")

    # La légende est écrite : la couleur n'est jamais la seule information
    st.markdown("**Légende**")
    st.markdown("\n".join(f"- **{couleur}** : {sens}" for couleur, sens in legende_carte(resultat["avec_masque"])))

    st.download_button(
        "Télécharger la carte (PNG)",
        data=image,
        file_name=nom_fichier_carte(reussite["nom_cube"]),
        mime="image/png",
        key=f"inf_cube_telechargement_{run_id}",
    )


def afficher_resultat(run_id, utilisateur, reussite):
    """Affiche les chiffres et la carte du dernier calcul réussi, avec sa date."""
    if reussite is None:
        st.caption("Aucun résultat pour le moment.")
        return

    st.markdown("**Dernier résultat**")
    st.caption(
        f"Cube {reussite['nom_cube']} (split {reussite['split']}), "
        f"calculé le {formater_date(reussite['termine_le'])}"
    )

    resultat = reussite["statut"].get("resultat")
    if not resultat:
        st.caption("Le résultat de ce calcul n'est pas lisible.")
        return

    # Un bandeau de chiffres clés, puis la liste complète
    lignes = lignes_resultat_cube(resultat)
    colonnes = st.columns(3)
    for colonne, (nom, valeur) in zip(colonnes, (lignes[0], lignes[1], lignes[5])):
        colonne.metric(nom, valeur, border=True)
    st.markdown("  \n".join(f":gray[{nom}] : **{valeur}**" for nom, valeur in lignes))

    # Les métriques existent seulement si le cube avait un masque annoté
    metriques = lignes_metriques_cube(resultat)
    if metriques:
        st.markdown("**Métriques sur les patches** (comparés au masque annoté)")
        st.markdown("  \n".join(f":gray[{nom}] : **{valeur}**" for nom, valeur in metriques))
        confusion = resultat["metriques"]
        st.caption(
            f"Vrais positifs : {confusion['vp']} | Faux positifs : {confusion['fp']} | "
            f"Vrais négatifs : {confusion['vn']} | Faux négatifs : {confusion['fn']}"
        )
    elif resultat["avec_masque"]:
        st.caption("Les métriques ne sont pas calculées : le masque ne contient qu'une seule sorte de patch.")
    else:
        st.caption("Ce cube n'a pas de masque annoté : pas de métriques.")

    afficher_carte(run_id, utilisateur, reussite, resultat)


# ---------------------------------------------------------------------------
# La carte 3
# ---------------------------------------------------------------------------

def contenu_carte(modele, etait_actif):
    """
    Contenu de la carte 3. Cette fonction est un fragment : tant que le calcul
    est actif, elle se relance toute seule sans recharger la page.
    """
    run_id = modele["run_id"]
    utilisateur = st.session_state.get("username")

    evaluation = lire_inference_cube(run_id)
    etat = etat_de_l_evaluation(evaluation) if evaluation else None
    actif = bool(evaluation and evaluation["vivant"])

    # Le calcul vient de se terminer : on recharge toute la page, ce qui arrête
    # le rafraîchissement automatique et met à jour les autres cartes
    if etait_actif and not actif:
        st.rerun()

    st.markdown(f"**{TITRE}**")
    st.caption(EXPLICATION)
    st.info(NOTE)

    boutons(modele, utilisateur, evaluation, actif)

    if etat is not None:
        libelle, couleur = LIBELLES_ETAT[etat]
        st.badge(libelle, color=couleur)
        messages_etat(evaluation, etat, actif)
        if etat == "en_cours":
            barre_progression(evaluation["statut"])

    # Le dernier bon résultat reste affiché même si un nouveau calcul échoue
    afficher_resultat(run_id, utilisateur, lire_derniere_reussite_cube(run_id))

    if evaluation is not None:
        with st.expander("Journal"):
            journal = lire_journal(evaluation["dossier"], nom_journal=NOM_JOURNAL_CUBE)
            st.code(journal or "Aucune sortie pour le moment.", language=None)


def carte_cube(modele):
    """Affiche la carte 3 du modèle choisi, avec rafraîchissement automatique si le calcul est actif."""
    evaluation = lire_inference_cube(modele["run_id"])
    etait_actif = bool(evaluation and evaluation["vivant"])

    # Rafraîchissement automatique seulement tant que le calcul est actif
    fragment = st.fragment(run_every=INTERVALLE_SUIVI if etait_actif else None)(contenu_carte)
    with st.container(border=True):
        fragment(modele, etait_actif)
