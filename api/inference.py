"""
api/inference.py

Logique d'inférence, sans FastAPI : on charge un modèle depuis MLflow, on lit
un patch dans le CSV d'un dataset, puis on calcule son score d'anomalie.

Les fonctions communes avec le worker (chargement du modèle, CSV avec chemins
absolus, scores d'un CSV) sont dans modules/apprentissage/evaluation/scores.py.
Ici, il ne reste que ce qui sert à l'API : la mémoire des modèles et des
datasets déjà chargés, et le calcul d'un seul patch.

Les imports lourds (torch, mlflow, numpy) sont faits à l'intérieur des
fonctions : ainsi ce fichier peut être importé (et testé) sans torch,
par exemple dans la CI GitHub.
"""

import threading

from modules.apprentissage.evaluation.scores import (
    charger_modele_mlflow,
    choisir_device,
    csv_absolu,
    verifier_dataset,
)
from modules.apprentissage.gestion_entrainement import DOSSIER_PATCHING, chemin_csv

# Mémoire de l'API : un modèle et un dataset ne sont chargés qu'une seule fois,
# puis réutilisés à chaque requête (c'est l'intérêt de l'API).
_modeles = {}    # run_id -> modèle chargé
_datasets = {}   # chemin du CSV -> dataset chargé

# Évite que deux requêtes chargent le même modèle en même temps
_verrou = threading.Lock()


def charger_modele(run_id: str):
    """
    Renvoie le modèle de ce run. Il n'est chargé depuis MLflow qu'une seule
    fois : les requêtes suivantes réutilisent celui gardé en mémoire.
    """
    with _verrou:
        if run_id not in _modeles:
            _modeles[run_id] = charger_modele_mlflow(run_id)
        return _modeles[run_id]


def charger_dataset(dataset, split: str, format_patches: str, fraction: int):
    """Charge le dataset de patches d'un split (une seule fois)."""
    dossier = verifier_dataset(dataset)

    # Même chemin de CSV que pour l'entraînement (lève FileNotFoundError si absent)
    csv = chemin_csv(dossier, split, format_patches, fraction)

    if csv not in _datasets:
        from modules.apprentissage.entrainement.dataloader_patches import HSIDataset

        racine_patches = dossier / DOSSIER_PATCHING
        _datasets[csv] = HSIDataset(csv_file=csv_absolu(csv, racine_patches))
    return _datasets[csv]


def predire_patch(run_id, dataset, split, format_patches, fraction, index, seuil) -> dict:
    """
    Calcule le score d'anomalie d'un patch et sa décision (comme dans le
    notebook d'inférence).

    index : numéro de la ligne du patch dans le CSV (0 = première ligne).
    seuil : le patch est ANORMAL si son score est supérieur ou égal au seuil.
    """
    import numpy as np
    import torch

    modele = charger_modele(run_id)
    donnees = charger_dataset(dataset, split, format_patches, fraction)

    if not 0 <= index < len(donnees):
        raise ValueError(f"index doit être entre 0 et {len(donnees) - 1}")

    # Le patch (tensor de 3 canaux) et son vrai label
    patch = donnees[index]
    device = choisir_device()
    image = patch.image.unsqueeze(0).to(device)    # ajoute la dimension "batch"

    # Inférence, sans calcul de gradient (inutile hors entraînement)
    with torch.no_grad():
        sortie = modele(image)

    score = float(sortie.pred_score.flatten()[0].cpu())
    carte = sortie.anomaly_map.squeeze().cpu().numpy()
    label_reel = int(patch.gt_label.item())

    prediction = 1 if score >= seuil else 0

    return {
        "run_id": run_id,
        "index": index,
        "nb_patches": len(donnees),
        "label_reel": label_reel,
        "score": score,
        "seuil": seuil,
        "prediction": "ANORMAL" if prediction == 1 else "NORMAL",
        "correct": prediction == label_reel,
        "device": device,
        # Le premier canal du patch (les 3 canaux sont identiques)
        "image": np.round(patch.image[0].numpy(), 4).tolist(),
        "carte_anomalie": np.round(carte, 4).tolist(),
    }