"""
api/crud/modeles.py

Les opérations sur les modèles. Les routes (dossier routers/) appellent
ces fonctions : elles ne parlent jamais à MLflow directement.
"""

from pathlib import Path

from api import calculs, inference
from modules.apprentissage.evaluation import mlflow_run
from modules.apprentissage.evaluation.scores import verifier_dataset as dataset_autorise


def verifier_proprietaire(run_id: str, utilisateur: str):
    """
    Vérifie que le modèle appartient à cet utilisateur.

    Le nom du propriétaire est le tag "utilisateur" du run MLflow, écrit
    pendant l'entraînement.
    Lève FileNotFoundError si le run n'existe pas, et PermissionError si le
    modèle appartient à quelqu'un d'autre.
    """
    run = mlflow_run.lire_run(run_id)
    proprietaire = run.data.tags.get("utilisateur")
    if proprietaire != utilisateur:
        raise PermissionError("Ce modèle appartient à un autre utilisateur.")


def verifier_dataset(run_id: str, dataset: str):
    """
    Vérifie que le modèle a été entraîné sur ce dataset.

    Le nom du dataset est le tag "dataset" du run MLflow, écrit pendant
    l'entraînement. Sans cette règle, un utilisateur pourrait lire les patches
    de n'importe quel dataset du serveur avec son propre modèle.
    Lève PermissionError si le dataset n'est pas celui du modèle (ou si le
    run n'a pas ce tag, comme les anciens runs).
    """
    run = mlflow_run.lire_run(run_id)
    nom_attendu = run.data.tags.get("dataset")
    if not nom_attendu or Path(dataset).name != nom_attendu:
        raise PermissionError("Ce modèle n'a pas été entraîné sur ce dataset.")


def lire_evaluation(run_id: str) -> dict:
    """Renvoie le seuil et les métriques du test enregistrés dans MLflow."""
    return mlflow_run.lire_evaluation_stockee(run_id)


def predire_patch(demande) -> dict:
    """Calcule le score et la décision d'un patch (demande : un DemandePatch)."""
    seuil = demande.seuil
    if seuil is None:
        # Pas de seuil donné : on prend celui enregistré avec le modèle
        stocke = mlflow_run.lire_seuil_stocke(demande.run_id)
        if stocke is None:
            raise ValueError(
                "Aucun seuil pour ce modèle : donnez un seuil, ou calculez-le "
                "d'abord depuis la page Inférence."
            )
        seuil = stocke["seuil"]

    return inference.predire_patch(
        run_id=demande.run_id,
        dataset=demande.dataset,
        split=demande.split,
        format_patches=demande.format_patches,
        fraction=demande.fraction,
        index=demande.index,
        seuil=seuil,
    )


def lister_cubes_du_modele(run_id: str, split: str) -> list:
    """
    Renvoie les noms des cubes d'un split du dataset du modèle (liste vide si
    le split n'existe pas).

    Le dataset est lu dans les paramètres du run MLflow : l'utilisateur ne
    donne jamais de chemin.
    Lève ValueError si le run n'a pas de dataset.
    """
    # Import ici : ce fichier charge torch, absent de la CI
    from modules.apprentissage.patching.data_utils import lister_cubes

    parametres = mlflow_run.lire_run(run_id).data.params
    if "dataset" not in parametres:
        raise ValueError("Ce modèle n'a pas de dataset enregistré.")

    dataset = dataset_autorise(parametres["dataset"])
    return lister_cubes(str(dataset), split)


def verifier_cube(run_id: str, split: str, nom_cube: str):
    """
    Vérifie que ce cube existe dans le dataset du modèle.

    Seuls les cubes listés dans le dataset sont acceptés : le nom donné par
    l'utilisateur n'est jamais utilisé pour construire un chemin sans cette vérification.
    Lève ValueError si le run n'a pas de dataset, et FileNotFoundError si le
    cube n'existe pas.
    """
    if nom_cube not in lister_cubes_du_modele(run_id, split):
        raise FileNotFoundError(f"Cube introuvable : {nom_cube} (split {split})")


def lancer_inference_cube(run_id: str, split: str, nom_cube: str, utilisateur: str):
    """
    Lance l'inférence du modèle sur un cube en arrière-plan. Renvoie l'identifiant du job.

    Lève ValueError si la demande n'est pas valide (par exemple un modèle sans
    seuil), FileNotFoundError si le cube n'existe pas, et calculs.CalculEnCours
    si un autre calcul tourne.
    """
    # Le seuil décide si un patch est anormal : on le vérifie tout de suite
    if mlflow_run.lire_seuil_stocke(run_id) is None:
        raise ValueError("Le seuil de ce modèle n'est pas encore calculé : lancez d'abord le seuil.")
    verifier_cube(run_id, split, nom_cube)
    return calculs.lancer_inference_cube(run_id, split, nom_cube, utilisateur)


def arreter_inference_cube(run_id: str) -> bool:
    """Demande l'arrêt de l'inférence en cours. Renvoie False s'il n'y en a pas."""
    return calculs.arreter_inference_cube(run_id)


def lire_carte_cube(run_id: str) -> bytes:
    """Renvoie l'image PNG de la carte du dernier cube analysé avec ce modèle."""
    return calculs.lire_carte_cube(run_id)


def lancer_evaluation(run_id: str, etape: str, fraction_test: int, utilisateur: str):
    """
    Lance le calcul du seuil ou du test en arrière-plan. Renvoie l'identifiant du job.

    Lève ValueError si la demande n'est pas valide (par exemple le test sans
    seuil), et calculs.CalculEnCours si un autre calcul tourne.
    """
    # Le test a besoin du seuil : on le vérifie tout de suite
    if etape == "test" and mlflow_run.lire_seuil_stocke(run_id) is None:
        raise ValueError("Le seuil de ce modèle n'est pas encore calculé : lancez d'abord le seuil.")
    return calculs.lancer_calcul(run_id, etape, fraction_test, utilisateur)


def arreter_evaluation(run_id: str, etape: str) -> bool:
    """Demande l'arrêt du calcul en cours. Renvoie False s'il n'y en a pas."""
    return calculs.arreter_calcul(run_id, etape)


def lire_figure(run_id: str, etape: str) -> bytes:
    """Renvoie l'image PNG de la figure d'une étape ("seuil" ou "test")."""
    return mlflow_run.lire_figure(run_id, etape)
