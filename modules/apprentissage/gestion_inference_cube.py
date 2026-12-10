"""
modules/apprentissage/gestion_inference_cube.py

Lancement, suivi et arrêt de l'analyse d'un cube entier par un modèle entraîné,
sans interface Streamlit.

L'application ne calcule rien : elle demande le calcul à l'API d'inférence
(demander_analyse), qui lance le script inference/inference_cube.py sur le
processeur et note l'état du job dans la collection MongoDB "jobs". Ce module
lit cet état (lire_inference_cube).

Deux sources d'information, réunies par lire_inference_cube :
  - MongoDB : l'état du job (en cours, terminé, erreur...) ;
  - les fichiers du dossier du calcul, écrits par l'API et par le script :

    entrainements/inferences_cube/<date>_cube/config.json    : demande envoyée au script
    entrainements/inferences_cube/<date>_cube/status.json    : état écrit par le script
    entrainements/inferences_cube/<date>_cube/inference.log  : sortie du script
    entrainements/inferences_cube/<date>_cube/scores.csv     : un score par patch
    entrainements/inferences_cube/<date>_cube/carte.png      : image des zones anormales

Ce module n'importe jamais Streamlit.
"""

import re
from pathlib import Path

from modules import api_client
from modules.accueil_user import formater_duree
from modules.apprentissage.gestion_entrainement import lire_json
from modules.jobs import (
    ANNULE,
    EN_ATTENTE,
    ERREUR,
    ETATS_NON_FINIS,
    INTERROMPU,
    TERMINE,
    TYPE_EVALUATION,
    TYPE_INFERENCE_CUBE,
    dernier_job,
    existe_job_actif,
    get_jobs_collection,
)

# Splits où l'on peut choisir un cube (test en premier : c'est le choix par défaut)
SPLITS = ("test", "val", "train")

# Nom du journal écrit dans le dossier de chaque analyse
NOM_JOURNAL_CUBE = "inference.log"

# Forme du nom d'un format de patches : w{n_lines}_h{patch_size}_sl{stride_lines}_sc{stride_cols}
MOTIF_FORMAT = re.compile(r"^w(\d+)_h(\d+)_sl(\d+)_sc(\d+)$")


# ---------------------------------------------------------------------------
# Clé des jobs et calcul en cours
# ---------------------------------------------------------------------------

def cle_cube(run_id: str) -> str:
    """
    Renvoie la clé des jobs d'analyse de cube pour un modèle, par exemple "a1b2c3/cube".

    Elle sert à retrouver le dernier calcul d'un modèle.
    """
    return f"{run_id}/cube"


def un_calcul_tourne(jobs) -> bool:
    """
    Indique si l'API fait déjà un calcul : seuil, test ou analyse d'un cube.

    Ces calculs se partagent le processeur du serveur : un seul à la fois.
    """
    return existe_job_actif(jobs, TYPE_EVALUATION) or existe_job_actif(jobs, TYPE_INFERENCE_CUBE)


# ---------------------------------------------------------------------------
# Format des patches
# ---------------------------------------------------------------------------

def format_gere(format_patches):
    """
    Indique si l'analyse d'un cube sait traiter ce format de patches.

    Pour l'instant : des patches d'une seule ligne (n_lines = 1) et sans
    recouvrement (le pas est au moins égal à la taille du patch).

    Renvoie (True, "") si le format est géré, sinon (False, la raison).
    """
    correspondance = MOTIF_FORMAT.match(str(format_patches))
    if correspondance is None:
        return False, f"Le format de patches « {format_patches} » n'est pas lisible."

    n_lines, patch_size, stride_lines, stride_cols = (int(n) for n in correspondance.groups())
    if n_lines != 1:
        return False, (
            f"Ce modèle a été entraîné avec des patches de {n_lines} lignes : "
            "seuls les patches d'une ligne sont gérés pour l'instant."
        )
    if stride_lines < n_lines or stride_cols < patch_size:
        return False, "Les patches de ce format se recouvrent : ce cas n'est pas encore géré."
    return True, ""


# ---------------------------------------------------------------------------
# Demandes à l'API
# ---------------------------------------------------------------------------

def lister_cubes_disponibles(run_id, split, utilisateur) -> list:
    """
    Demande à l'API les cubes du dataset de ce modèle, pour un split.

    Renvoie la liste des noms (vide si le split n'existe pas). Lève
    api_client.ErreurApi si l'API refuse ou ne répond pas.
    """
    if split not in SPLITS:
        raise ValueError(f"Split inconnu : {split} (attendu : test, val ou train)")
    return api_client.lister_cubes_du_modele(utilisateur, run_id, split)["cubes"]


def demander_analyse(run_id, split, nom_cube, utilisateur):
    """
    Demande à l'API d'analyser ce cube avec ce modèle (sur le processeur).

    Lève ValueError si une valeur n'est pas valide, et api_client.ErreurApi si
    l'API refuse (calcul déjà en cours, modèle d'un autre utilisateur...) ou ne répond pas.
    """
    if not run_id:
        raise ValueError("Aucun modèle n'a été choisi.")
    if split not in SPLITS:
        raise ValueError(f"Split inconnu : {split} (attendu : test, val ou train)")
    if not nom_cube:
        raise ValueError("Aucun cube n'a été choisi.")
    return api_client.lancer_inference_cube(utilisateur, run_id, split, nom_cube)


def demander_arret_analyse(run_id, utilisateur):
    """Demande à l'API d'arrêter l'analyse en cours (levée de api_client.ErreurApi en cas de refus)."""
    return api_client.arreter_inference_cube(utilisateur, run_id)


def lire_carte(run_id, utilisateur) -> bytes:
    """Récupère l'image PNG de la carte du dernier cube analysé (levée de ErreurApi en cas de refus)."""
    return api_client.lire_carte_cube(utilisateur, run_id)


# ---------------------------------------------------------------------------
# Suivi
# ---------------------------------------------------------------------------

def construire_inference_cube(job: dict) -> dict:
    """
    Prépare le dictionnaire décrit dans lire_inference_cube à partir d'un job de la base.

    L'état est complété comme pour une évaluation : status.json donne l'avancement
    écrit par le script, et l'état du job couvre les cas où le script n'a rien écrit.
    """
    etat = job["etat"]
    parametres = job["parametres"]
    dossier = Path(job["dossier"]) if job.get("dossier") else None

    # Fichier écrit par le script (absent tant que le calcul n'a pas démarré)
    statut = (lire_json(dossier / "status.json") if dossier else None) or {}

    if etat == ANNULE:
        statut = {**statut, "state": "stopped"}
    elif etat == TERMINE and not statut:
        statut = {"state": "done"}
    elif etat in (ERREUR, INTERROMPU) and not statut.get("message"):
        statut = {**statut, "message": job.get("message", "")}

    return {
        "job_id": job["_id"],
        "run_id": parametres["run_id"],
        "split": parametres["split"],
        "nom_cube": parametres["nom_cube"],
        "dossier": dossier,
        "vivant": etat in ETATS_NON_FINIS,
        "en_attente": etat == EN_ATTENTE,
        "arret_demande": bool(job.get("arret_demande")),
        "etat_job": etat,
        "statut": statut,
        "utilisateur": job.get("utilisateur"),
        "cree_le": job.get("cree_le"),
        "demarre_le": job.get("demarre_le"),
        "termine_le": job.get("termine_le"),
    }


def lire_inference_cube(run_id: str):
    """
    Renvoie le dernier calcul d'analyse de cube de ce modèle (en cours, terminé
    ou raté), ou None s'il n'y en a jamais eu.

    Dictionnaire renvoyé :
        job_id, run_id : identifiants du job et du modèle
        split, nom_cube : le cube analysé
        dossier       : dossier du calcul, ou None tant que le script n'est pas lancé
        vivant        : True si le calcul tourne
        en_attente    : True si le calcul n'a pas démarré
        arret_demande : True si l'utilisateur a demandé l'arrêt
        etat_job      : état du job dans MongoDB
        statut        : contenu de status.json, complété avec l'état du job.
                        Une fois terminé, la clé "resultat" contient les chiffres.
        utilisateur, cree_le, demarre_le, termine_le : infos du job

    Pour l'état lisible (en_cours, termine, erreur...), utiliser
    gestion_evaluation.etat_de_l_evaluation sur ce dictionnaire.
    """
    job = dernier_job(get_jobs_collection(), TYPE_INFERENCE_CUBE, cle_cube(run_id))
    if job is None:
        return None
    return construire_inference_cube(job)


def lire_derniere_reussite_cube(run_id: str):
    """
    Renvoie le dernier calcul RÉUSSI de ce modèle (même dictionnaire que
    lire_inference_cube), ou None s'il n'y en a pas.

    Sert à garder le résultat affiché quand un nouveau calcul échoue ou est arrêté.
    """
    job = dernier_job(
        get_jobs_collection(), TYPE_INFERENCE_CUBE, cle_cube(run_id), etats=(TERMINE,)
    )
    if job is None:
        return None
    return construire_inference_cube(job)


# ---------------------------------------------------------------------------
# Textes du résultat
# ---------------------------------------------------------------------------

def en_pourcentage(partie, total) -> str:
    """Renvoie une part en pourcentage, avec une virgule : "23,2 %" ("-" si le total est nul)."""
    if not total:
        return "-"
    return f"{100 * partie / total:.1f} %".replace(".", ",")


def lignes_resultat_cube(resultat: dict) -> list:
    """
    Renvoie les chiffres d'un calcul sous forme de liste (nom, valeur), prête à
    être affichée. Les valeurs sont déjà mises en forme (texte).

    resultat : le dictionnaire "resultat" de status.json
    """
    if not resultat:
        return []

    anormaux = resultat["nb_anormaux_predits"]
    total = resultat["nb_patches"]
    return [
        ("Patches analysés", str(total)),
        ("Patches déclarés anormaux", f"{anormaux} ({en_pourcentage(anormaux, total)})"),
        ("Seuil", f"{resultat['seuil']:.4f}"),
        ("Taille du cube", f"{resultat['hauteur']} lignes, {resultat['largeur']} colonnes"),
        ("Pixels non analysés", str(resultat["pixels_non_couverts"])),
        ("Durée du calcul", formater_duree(resultat["duree_secondes"])),
    ]


def lignes_metriques_cube(resultat: dict) -> list:
    """
    Renvoie les métriques des patches (nom, valeur), ou une liste vide si le
    cube n'avait pas de masque annoté (ou pas les deux classes de patches).
    """
    metriques = (resultat or {}).get("metriques")
    if not metriques:
        return []
    return [
        ("Accuracy", f"{metriques['accuracy']:.4f}"),
        ("F1", f"{metriques['f1']:.4f}"),
        ("Précision", f"{metriques['precision']:.4f}"),
        ("Rappel", f"{metriques['rappel']:.4f}"),
        ("AUC", f"{metriques['auc']:.4f}"),
    ]


def legende_carte(avec_masque: bool) -> list:
    """
    Renvoie la légende de la carte : une liste de (couleur, signification).

    Les couleurs sont celles de inference_cube.py. La signification est écrite
    en toutes lettres : la couleur ne doit jamais être la seule information.
    """
    if avec_masque:
        legende = [
            ("Violet", "anomalie du masque annoté, détectée par le modèle"),
            ("Vert", "anomalie du masque annoté, non détectée par le modèle"),
            ("Cyan", "zone déclarée anormale par le modèle, absente du masque annoté (fausse alarme)"),
        ]
    else:
        legende = [("Cyan", "zone déclarée anormale par le modèle")]
    legende.append(("Gris", "zone non analysée (bord que les patches ne couvrent pas)"))
    legende.append(("Sans couleur", "zone analysée et déclarée normale"))
    return legende


def description_carte(nom_cube: str, resultat: dict) -> str:
    """Renvoie le texte alternatif de la carte (décrit l'image pour qui ne la voit pas)."""
    anormaux = resultat["nb_anormaux_predits"]
    total = resultat["nb_patches"]
    return (
        f"Carte du cube {nom_cube} : {anormaux} patches déclarés anormaux sur {total} "
        f"({en_pourcentage(anormaux, total)}), colorés sur la photo RGB du cube."
    )


def nom_fichier_carte(nom_cube: str) -> str:
    """Renvoie un nom de fichier sûr pour le téléchargement de la carte (sans parenthèses ni espaces)."""
    return "carte_" + re.sub(r"[^\w.\-]", "_", nom_cube) + ".png"
