"""
api/calculs.py

Calculs lancés par l'API : le seuil (sur le CSV val) et le test (sur le CSV
test) d'un modèle, sur le processeur.

Principe :
  1. l'API crée un job dans la collection MongoDB "jobs" (déjà "en cours"),
     puis lance le script evaluer_mlflow.py dans un processus à part, sans GPU ;
  2. un petit fil d'exécution (thread) surveille ce processus : il rafraîchit
     le job, vérifie si l'utilisateur a demandé l'arrêt, puis note l'état final ;
  3. l'application Streamlit lit l'état du job dans MongoDB et les fichiers
     écrits par le script (status.json), comme elle le faisait pour le worker.

Un seul calcul à la fois : si un autre tourne, la demande est refusée.
Cela suppose une seule API (un seul processus uvicorn).
"""

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime

from pymongo.errors import PyMongoError

from modules.apprentissage.etape_parametrage import FRACTIONS
from modules.apprentissage.gestion_entrainement import ecrire_json, lire_json
from modules.apprentissage.gestion_evaluation import (
    DOSSIER_EVALUATIONS,
    ETAPES,
    NOM_JOURNAL,
    SCRIPT_EVALUATION,
    cle_job,
)
from modules.config import RACINE_PROJET
from modules.jobs import (
    ANNULE,
    ERREUR,
    ETATS_NON_FINIS,
    EXECUTEUR_API,
    TERMINE,
    TYPE_EVALUATION,
    arret_est_demande,
    creer_job,
    dernier_job,
    demander_arret,
    existe_job_actif,
    get_jobs_collection,
    marquer_interrompus,
    mettre_a_jour,
    terminer_job,
)

journal = logging.getLogger("api")

# Secondes entre deux vérifications d'un calcul qui tourne
INTERVALLE_SURVEILLANCE = 2

# Secondes laissées au script pour s'arrêter poliment avant de le forcer
DELAI_ARRET_POLI = 8

# Nombre de threads de calcul de torch. Modifiable avec EVALUATION_NB_THREADS
# dans le .env : cela évite que le calcul prenne tout le processeur du serveur.
NB_THREADS_PAR_DEFAUT = "4"

# Évite que deux demandes lancent un calcul en même temps
_verrou = threading.Lock()


class CalculEnCours(RuntimeError):
    """Un calcul tourne déjà : il faut attendre sa fin."""


# ---------------------------------------------------------------------------
# Lancement d'un processus (même principe que dans worker.py)
# ---------------------------------------------------------------------------

def lancer_processus(commande: list, fichier_journal, environnement=None):
    """
    Lance une commande dans un processus indépendant et renvoie ce processus.
    Tout ce qu'elle affiche est écrit dans fichier_journal. Le processus a sa
    propre "session" : on peut l'arrêter avec ses sous-processus.
    """
    with open(fichier_journal, "wb") as fichier:
        return subprocess.Popen(
            commande,
            stdout=fichier,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=environnement,
            start_new_session=True,
        )


def arreter_processus(processus):
    """
    Arrête un processus lancé par lancer_processus, avec tout son groupe :
    d'abord poliment (SIGTERM), puis de force (SIGKILL) après DELAI_ARRET_POLI secondes.
    """
    try:
        os.killpg(processus.pid, signal.SIGTERM)
        debut = time.time()
        while processus.poll() is None:
            if time.time() - debut > DELAI_ARRET_POLI:
                os.killpg(processus.pid, signal.SIGKILL)
                break
            time.sleep(0.2)
        processus.wait()
    except ProcessLookupError:
        pass  # le processus était déjà terminé


def environnement_cpu() -> dict:
    """
    Environnement du script : aucun GPU visible, un nombre limité de threads,
    et la racine du projet dans PYTHONPATH (pour les "import modules...").
    """
    nb_threads = os.getenv("EVALUATION_NB_THREADS", NB_THREADS_PAR_DEFAUT)
    return {
        **os.environ,
        "CUDA_VISIBLE_DEVICES": "",
        "OMP_NUM_THREADS": nb_threads,
        "MKL_NUM_THREADS": nb_threads,
        "PYTHONPATH": os.pathsep.join(
            [str(RACINE_PROJET), os.environ.get("PYTHONPATH", "")]
        ).rstrip(os.pathsep),
    }


# ---------------------------------------------------------------------------
# Lancement d'un calcul
# ---------------------------------------------------------------------------

def preparer_script(run_id, etape, fraction_test, utilisateur):
    """
    Prépare le dossier du calcul (config.json, status.json) et lance le script.

    Renvoie (processus, dossier). Le dossier est celui que Streamlit lit pour
    afficher l'avancement : entrainements/evaluations/<date>_<étape>.
    """
    nom = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + etape
    dossier = DOSSIER_EVALUATIONS / nom
    dossier.mkdir(parents=True, exist_ok=True)

    # Ce fichier est lu par le script : le modèle, l'étape et la fraction du test
    ecrire_json(dossier / "config.json", {
        "run_id": run_id,
        "etape": etape,
        "fraction_test": fraction_test,
        "utilisateur": utilisateur,
    })
    ecrire_json(dossier / "status.json", {"state": "starting", "run_id": run_id, "etape": etape})

    processus = lancer_processus(
        [sys.executable, str(SCRIPT_EVALUATION), "--dossier", str(dossier)],
        dossier / NOM_JOURNAL,
        environnement_cpu(),
    )
    return processus, dossier


def lancer_calcul(run_id: str, etape: str, fraction_test: int, utilisateur: str):
    """
    Lance le calcul du seuil ou du test en arrière-plan et renvoie l'identifiant
    du job. La réponse est immédiate : le calcul continue après le retour.

    Lève ValueError si l'étape ou la fraction n'est pas valide, et
    CalculEnCours si un autre calcul tourne déjà.
    """
    if etape not in ETAPES:
        raise ValueError(f"Étape inconnue : {etape} (attendu : seuil ou test)")
    if fraction_test not in FRACTIONS:
        raise ValueError(f"Fraction du test non proposée : {fraction_test}")

    jobs = get_jobs_collection()
    parametres = {"run_id": run_id, "etape": etape, "fraction_test": fraction_test}

    # La vérification et la création du job sont faites ensemble : deux
    # demandes simultanées ne peuvent pas lancer deux calculs
    with _verrou:
        if existe_job_actif(jobs, TYPE_EVALUATION):
            raise CalculEnCours("Un calcul est déjà en cours : attendez sa fin avant d'en lancer un autre.")
        job_id = creer_job(
            jobs, TYPE_EVALUATION, parametres, utilisateur=utilisateur,
            cle=cle_job(run_id, etape), executeur=EXECUTEUR_API, demarre=True,
        )

    try:
        processus, dossier = preparer_script(run_id, etape, fraction_test, utilisateur)
    except Exception as erreur:
        terminer_job(jobs, job_id, ERREUR, f"Impossible de lancer le calcul : {erreur}")
        raise

    # Le dossier et le numéro du processus sont notés dans le job (lus par Streamlit)
    mettre_a_jour(
        jobs, job_id, pid=processus.pid, dossier=str(dossier), journal=str(dossier / NOM_JOURNAL)
    )
    threading.Thread(
        target=surveiller, args=(jobs, job_id, processus, dossier), daemon=True
    ).start()
    return job_id


# ---------------------------------------------------------------------------
# Surveillance
# ---------------------------------------------------------------------------

def noter_arret(dossier):
    """Après un arrêt demandé : status.json passe à "stopped" (lu par Streamlit)."""
    statut = lire_json(dossier / "status.json") or {}
    ecrire_json(dossier / "status.json", {
        **statut, "state": "stopped", "updated_at": datetime.now().isoformat(),
    })


def surveiller(jobs, job_id, processus, dossier):
    """
    Attend la fin du processus, puis note l'état final du job (termine, erreur
    ou annule). Tourne dans un thread.

    Toutes les INTERVALLE_SURVEILLANCE secondes : on rafraîchit la "dernière
    activité" du job et on regarde si l'utilisateur a demandé l'arrêt. Si
    MongoDB ne répond pas un instant, le calcul continue et on réessaie.
    """
    resultat = None
    while processus.poll() is None:
        try:
            mettre_a_jour(jobs, job_id)
            if arret_est_demande(jobs, job_id):
                arreter_processus(processus)
                resultat = ANNULE
                break
        except PyMongoError as erreur:
            journal.warning("MongoDB ne répond pas pendant la surveillance : %s", erreur)
        time.sleep(INTERVALLE_SURVEILLANCE)

    code = processus.returncode
    if resultat == ANNULE:
        noter_arret(dossier)
        message = "Arrêté à la demande de l'utilisateur."
    elif code == 0:
        resultat, message = TERMINE, "Calcul terminé."
    else:
        resultat = ERREUR
        message = f"Le script s'est arrêté avec une erreur (code {code}). Voir le journal."

    # Quelques essais : l'état final ne doit pas être perdu si MongoDB bloque un instant
    for _ in range(5):
        try:
            terminer_job(jobs, job_id, resultat, message)
            return
        except PyMongoError as erreur:
            journal.warning("État final du job non noté : %s", erreur)
            time.sleep(INTERVALLE_SURVEILLANCE)


# ---------------------------------------------------------------------------
# Arrêt et redémarrage
# ---------------------------------------------------------------------------

def arreter_calcul(run_id: str, etape: str) -> bool:
    """
    Demande l'arrêt du calcul en cours de cette étape pour ce modèle.

    Renvoie False s'il n'y a aucun calcul en cours. Le thread de surveillance
    arrête le script dans les secondes qui suivent.
    """
    jobs = get_jobs_collection()
    job = dernier_job(jobs, TYPE_EVALUATION, cle_job(run_id, etape), etats=ETATS_NON_FINIS)
    if job is None:
        return False
    return demander_arret(jobs, job["_id"])


def marquer_calculs_interrompus():
    """
    À appeler au démarrage de l'API : les calculs restés "en cours" se sont
    arrêtés avec l'ancienne API, ils sont notés "interrompu".

    Un problème avec MongoDB ne doit pas empêcher l'API de démarrer.
    """
    try:
        nombre = marquer_interrompus(get_jobs_collection(), executeur=EXECUTEUR_API)
        if nombre:
            journal.warning("%s calcul(s) marqué(s) comme interrompu(s).", nombre)
    except PyMongoError as erreur:
        journal.warning("Calculs interrompus non marqués (MongoDB injoignable) : %s", erreur)
