"""
api/crud/modeles.py

Les opérations sur les modèles. Les routes (dossier routers/) appellent
ces fonctions : elles ne parlent jamais à MLflow directement.
"""

from api import inference
from modules.apprentissage.evaluation import mlflow_run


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
