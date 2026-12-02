"""
api/inference.py

Logique d'inférence, sans FastAPI : on charge un modèle depuis MLflow, on lit
un patch dans le CSV d'un dataset, puis on calcule son score d'anomalie.

Les imports lourds (torch, mlflow, numpy) sont faits à l'intérieur des
fonctions : ainsi ce fichier peut être importé (et testé) sans torch,
par exemple dans la CI GitHub.
"""

import hashlib
import os
import tempfile
import threading
from pathlib import Path

import pandas as pd

from modules.apprentissage.gestion_entrainement import DOSSIER_PATCHING, chemin_csv
from modules.config import MLFLOW_URL_INTERNE
from modules.datasets.chemins import DATASETS_PATH

# Mémoire de l'API : un modèle et un dataset ne sont chargés qu'une seule fois,
# puis réutilisés à chaque requête (c'est l'intérêt de l'API).
_modeles = {}    # run_id -> modèle chargé
_datasets = {}   # chemin du CSV -> dataset chargé

# Évite que deux requêtes chargent le même modèle en même temps
_verrou = threading.Lock()

# Dossier temporaire où sont écrits les CSV avec des chemins absolus
DOSSIER_CSV_TEMP = Path(tempfile.gettempdir()) / "api_csv"


def verifier_dataset(dataset) -> Path:
    """
    Vérifie que le dataset est bien dans le dossier des datasets (DATASETS_PATH).

    Cela empêche de demander à l'API de lire un fichier ailleurs sur le serveur.
    Lève ValueError sinon. Renvoie le chemin complet du dataset.
    """
    chemin = Path(dataset).resolve()
    racine = Path(DATASETS_PATH).resolve()
    if racine != chemin and racine not in chemin.parents:
        raise ValueError(f"Dataset hors du dossier autorisé : {dataset}")
    return chemin


def choisir_device() -> str:
    """Renvoie "cuda" si un GPU est visible, sinon "cpu"."""
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


def charger_modele(run_id: str):
    """
    Charge le modèle enregistré dans MLflow pour ce run (une seule fois).

    Le modèle est celui que le script d'entraînement a enregistré dans
    l'artefact "model" du run, à chaque amélioration de la loss.
    """
    with _verrou:
        if run_id in _modeles:
            return _modeles[run_id]

        import mlflow
        import mlflow.pytorch

        mlflow.set_tracking_uri(MLFLOW_URL_INTERNE)
        device = choisir_device()
        try:
            # weights_only=False est nécessaire : le modèle a été enregistré
            # en entier (pickle). Il vient de notre propre serveur MLflow.
            modele = mlflow.pytorch.load_model(
                f"runs:/{run_id}/model", map_location=device, weights_only=False
            )
        except Exception as erreur:
            raise FileNotFoundError(
                f"Impossible de charger le modèle du run {run_id} : {erreur}"
            ) from erreur

        modele.eval()          # mode inférence (pas d'entraînement)
        modele.to(device)
        _modeles[run_id] = modele
        return modele


def csv_absolu(csv: Path, racine_patches: Path) -> Path:
    """
    Copie le CSV en rendant absolus les chemins des fichiers de patches.

    Dans le CSV d'origine, path_dat et path_npy sont relatifs à
    racine_patches (comme dans fastflow_mlflow.py). Un chemin déjà absolu
    reste inchangé. La copie est gardée dans un dossier temporaire.
    """
    DOSSIER_CSV_TEMP.mkdir(exist_ok=True)
    nom = hashlib.md5(str(csv).encode()).hexdigest() + ".csv"
    copie = DOSSIER_CSV_TEMP / nom

    # Si la copie existe déjà, on la réutilise
    if copie.exists():
        return copie

    df = pd.read_csv(csv)
    for colonne in ("path_dat", "path_npy"):
        df[colonne] = df[colonne].map(lambda p: str(Path(racine_patches) / p))
    df.to_csv(copie, index=False)
    return copie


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


def scores_dataset(modele, csv_absolu_path, progression=None, batch_size=128):
    """
    Calcule le score de tous les patches d'un CSV (comme run_inference dans
    les notebooks). Renvoie deux tableaux numpy : les scores et les labels.

    csv_absolu_path : CSV dont les chemins de patches sont absolus (voir csv_absolu)
    progression     : fonction facultative appelée après chaque lot avec
                      (nombre de patches traités, nombre total de patches)
    """
    import numpy as np
    import torch

    from modules.apprentissage.entrainement.hsi_datamodule import HSIDataModule

    # Nombre de processus qui lisent les patches en parallèle.
    # Modifiable avec API_NB_WORKERS dans le .env (voir docker-compose.yml).
    nb_workers = int(os.getenv("API_NB_WORKERS", "4"))

    # Même préparation des données que dans les notebooks : on ne veut que le split "test"
    donnees = HSIDataModule(
        train_csv=None, test_csv=csv_absolu_path,
        batch_size=batch_size, num_workers=nb_workers,
    )
    donnees._setup(stage="test")
    chargeur = donnees.test_dataloader()
    total = len(chargeur.dataset)

    device = choisir_device()
    scores = []
    labels = []
    for lot in chargeur:
        image = lot.image.to(device)
        with torch.no_grad():
            sortie = modele(image)
        scores.extend(sortie.pred_score.flatten().cpu().tolist())
        labels.extend(lot.gt_label.cpu().tolist())
        if progression is not None:
            progression(len(scores), total)

    return np.array(scores), np.array(labels, dtype=int)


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
