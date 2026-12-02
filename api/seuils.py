"""
api/seuils.py

Calcul du seuil optimisé d'un modèle, et enregistrement dans MLflow.

Principe :
  1. on calcule le score de TOUS les patches du CSV train (normaux et anormaux) ;
  2. on teste tous les seuils possibles ;
  3. on garde celui qui donne le meilleur F1 (meilleur compromis entre
     anomalies ratées et fausses alarmes).

Le calcul est long (environ 20 minutes pour 350 000 patches) : il tourne en
tâche de fond, et on suit son avancement avec lire_etat. À la fin, le seuil
est enregistré dans le run MLflow du modèle : il suit donc le modèle.

Les imports lourds (torch, mlflow) sont faits dans les fonctions, comme dans
inference.py.
"""

import threading
import time

import numpy as np

from api import inference
from modules.apprentissage.gestion_entrainement import DOSSIER_PATCHING, chemin_csv
from modules.config import MLFLOW_URL_INTERNE

# Nom des valeurs enregistrées dans le run MLflow (onglet "Metrics")
METRIQUE_SEUIL = "seuil_optimal"
METRIQUE_F1 = "seuil_f1"
METRIQUE_PRECISION = "seuil_precision"
METRIQUE_RAPPEL = "seuil_rappel"

# Avancement des calculs, gardé en mémoire : run_id -> dictionnaire d'état.
# Il est perdu si l'API redémarre (mais le seuil terminé est dans MLflow).
_calculs = {}

# Protège _calculs : l'API reçoit plusieurs requêtes en même temps
_verrou = threading.Lock()


# ---------------------------------------------------------------------------
# Le calcul du meilleur seuil
# ---------------------------------------------------------------------------

def meilleur_seuil(scores, labels) -> dict:
    """
    Trouve le seuil qui maximise le F1 (un patch est ANORMAL si score >= seuil).

    scores : tableau des scores des patches
    labels : tableau des vrais labels (0 = normal, tout le reste = anormal)

    Renvoie un dictionnaire : seuil, f1, precision, rappel.
    Lève ValueError s'il manque les patches normaux ou les patches anormaux.
    """
    scores = np.asarray(scores, dtype=float)
    anormal = (np.asarray(labels) > 0).astype(int)

    nb_anormaux = int(anormal.sum())
    if nb_anormaux == 0 or nb_anormaux == len(anormal):
        raise ValueError(
            "Le CSV doit contenir des patches normaux ET des patches anormaux "
            "pour calculer le seuil."
        )

    # On trie du score le plus grand au plus petit. Descendre dans la liste
    # revient à baisser le seuil : de plus en plus de patches sont déclarés anormaux.
    ordre = np.argsort(-scores, kind="stable")
    scores_tries = scores[ordre]
    anormal_tries = anormal[ordre]

    # Après chaque patch : combien d'anormaux trouvés (vrais positifs)
    # et combien de normaux déclarés anormaux (faux positifs)
    vrais_positifs = np.cumsum(anormal_tries)
    faux_positifs = np.cumsum(1 - anormal_tries)

    # Seuls comptent les endroits où le score change (un seuil coupe entre
    # deux valeurs différentes, jamais au milieu de scores identiques)
    fins_de_groupe = np.append(np.where(np.diff(scores_tries) != 0)[0], len(scores_tries) - 1)
    vp = vrais_positifs[fins_de_groupe]
    fp = faux_positifs[fins_de_groupe]
    seuils = scores_tries[fins_de_groupe]

    precision = vp / (vp + fp)
    rappel = vp / nb_anormaux
    f1 = 2 * precision * rappel / (precision + rappel + 1e-8)

    # En cas d'égalité, on garde le seuil le plus bas (comme le notebook)
    meilleur = len(f1) - 1 - int(np.argmax(f1[::-1]))

    return {
        "seuil": float(seuils[meilleur]),
        "f1": float(f1[meilleur]),
        "precision": float(precision[meilleur]),
        "rappel": float(rappel[meilleur]),
    }


# ---------------------------------------------------------------------------
# Lecture et écriture dans MLflow
# ---------------------------------------------------------------------------

def _client_mlflow():
    """Renvoie un client pour parler au serveur MLflow."""
    from mlflow.tracking import MlflowClient

    return MlflowClient(tracking_uri=MLFLOW_URL_INTERNE)


def lire_run(run_id: str):
    """Lit le run MLflow. Lève FileNotFoundError s'il n'existe pas."""
    try:
        return _client_mlflow().get_run(run_id)
    except Exception as erreur:
        raise FileNotFoundError(f"Run MLflow introuvable : {run_id} ({erreur})") from erreur


def lire_seuil_stocke(run_id: str):
    """
    Renvoie le seuil enregistré dans MLflow pour ce run (dictionnaire),
    ou None s'il n'a pas encore été calculé.
    """
    metriques = lire_run(run_id).data.metrics
    if METRIQUE_SEUIL not in metriques:
        return None
    return {
        "seuil": metriques[METRIQUE_SEUIL],
        "f1": metriques.get(METRIQUE_F1),
        "precision": metriques.get(METRIQUE_PRECISION),
        "rappel": metriques.get(METRIQUE_RAPPEL),
    }


def ecrire_seuil(run_id: str, resultat: dict, csv, nb_patches: int):
    """Enregistre le seuil dans le run MLflow (métriques et tags)."""
    client = _client_mlflow()
    client.log_metric(run_id, METRIQUE_SEUIL, resultat["seuil"])
    client.log_metric(run_id, METRIQUE_F1, resultat["f1"])
    client.log_metric(run_id, METRIQUE_PRECISION, resultat["precision"])
    client.log_metric(run_id, METRIQUE_RAPPEL, resultat["rappel"])
    # Pour savoir plus tard d'où vient le seuil
    client.set_tag(run_id, "seuil_csv", str(csv))
    client.set_tag(run_id, "seuil_nb_patches", str(nb_patches))


# ---------------------------------------------------------------------------
# Lancement et suivi du calcul
# ---------------------------------------------------------------------------

def preparer_csv_train(run_id: str):
    """
    Retrouve le CSV train du run à partir de ses paramètres MLflow
    (dataset, format_patches, fraction_csv), avec des chemins absolus.
    """
    parametres = lire_run(run_id).data.params
    for nom in ("dataset", "format_patches", "fraction_csv"):
        if nom not in parametres:
            raise ValueError(f"Le run {run_id} n'a pas le paramètre MLflow « {nom} ».")

    dossier = inference.verifier_dataset(parametres["dataset"])
    fraction = int(float(parametres["fraction_csv"]))

    # Toujours le split "train" (normaux et anormaux), comme dans le notebook
    csv = chemin_csv(dossier, "train", parametres["format_patches"], fraction)
    return inference.csv_absolu(csv, dossier / DOSSIER_PATCHING), csv


def _executer_calcul(run_id: str, csv_abs, csv):
    """Fait le calcul (dans un thread) et met à jour l'état du calcul."""
    etat = _calculs[run_id]

    def progression(traites, total):
        etat["traites"] = traites
        etat["total"] = total

    try:
        print(f"[INFO] Calcul du seuil du run {run_id}...", flush=True)
        modele = inference.charger_modele(run_id)
        scores, labels = inference.scores_dataset(modele, csv_abs, progression)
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
