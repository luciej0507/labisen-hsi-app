"""
api/seuils.py

Lancement du calcul du seuil optimisé d'un modèle, et suivi de son avancement.

ATTENTION : ce fichier est provisoire. Le calcul du seuil va passer dans le
worker (nouveau type de job), et ce fichier sera supprimé.

Le calcul lui-même (meilleur_seuil, lecture et écriture dans MLflow, scores
d'un CSV) est dans modules/apprentissage/evaluation/ : il est partagé avec le
worker. Ici, il ne reste que la tâche de fond et son état en mémoire.

Le calcul est long : il tourne en tâche de fond, et on suit son avancement
avec lire_etat. À la fin, le seuil est enregistré dans le run MLflow du
modèle : il suit donc le modèle.
"""

import threading
import time

from api import inference
from modules.apprentissage.evaluation.mlflow_run import (
    ecrire_seuil,
    lire_seuil_stocke,
    preparer_csv_train,
)
from modules.apprentissage.evaluation.scores import scores_dataset
from modules.apprentissage.evaluation.seuil import meilleur_seuil

# Avancement des calculs, gardé en mémoire : run_id -> dictionnaire d'état.
# Il est perdu si l'API redémarre (mais le seuil terminé est dans MLflow).
_calculs = {}

# Protège _calculs : l'API reçoit plusieurs requêtes en même temps
_verrou = threading.Lock()


def _executer_calcul(run_id: str, csv_abs, csv):
    """Fait le calcul (dans un thread) et met à jour l'état du calcul."""
    etat = _calculs[run_id]

    def progression(traites, total):
        etat["traites"] = traites
        etat["total"] = total

    try:
        print(f"[INFO] Calcul du seuil du run {run_id}...", flush=True)
        modele = inference.charger_modele(run_id)
        scores, labels = scores_dataset(modele, csv_abs, progression)
        resultat = meilleur_seuil(scores, labels)
        ecrire_seuil(run_id, resultat, csv, len(scores))
        etat.update(etat="termine", fin=time.time())
        print(f"[INFO] Seuil du run {run_id} : {resultat['seuil']:.4f}", flush=True)
    except Exception as erreur:
        print(f"[ERREUR] Calcul du seuil du run {run_id} : {erreur}", flush=True)
        etat.update(etat="erreur", message=str(erreur), fin=time.time())


def lancer_calcul(run_id: str) -> dict:
    """
    Démarre le calcul du seuil en tâche de fond et rend la main tout de suite.

    Un seul calcul à la fois (le GPU est partagé) : lève RuntimeError sinon.
    Lève FileNotFoundError ou ValueError si le run ou son CSV est introuvable.
    """
    # Vérifications rapides, pour répondre tout de suite en cas d'erreur
    csv_abs, csv = preparer_csv_train(run_id)

    with _verrou:
        if any(c["etat"] == "en cours" for c in _calculs.values()):
            raise RuntimeError("Un calcul de seuil est déjà en cours.")
        _calculs[run_id] = {
            "etat": "en cours", "traites": 0, "total": None,
            "debut": time.time(), "fin": None, "message": None,
        }

    threading.Thread(
        target=_executer_calcul, args=(run_id, csv_abs, csv), daemon=True
    ).start()
    return lire_etat(run_id)


def lire_etat(run_id: str) -> dict:
    """
    Renvoie l'état du calcul (None s'il n'y en a pas eu depuis le démarrage
    de l'API) et le seuil enregistré dans MLflow (None s'il n'existe pas).
    """
    calcul = _calculs.get(run_id)
    if calcul is not None:
        calcul = dict(calcul)
        fin = calcul["fin"] or time.time()
        calcul["duree_secondes"] = round(fin - calcul["debut"])
        if calcul["total"]:
            calcul["pourcentage"] = round(100 * calcul["traites"] / calcul["total"])

    return {
        "run_id": run_id,
        "calcul": calcul,
        "seuil": lire_seuil_stocke(run_id),
    }