"""api/routers/evaluation.py : la route qui lit le seuil et les métriques d'un modèle."""

import logging

from fastapi import APIRouter, Depends, HTTPException

from api.auth import utilisateur_courant
from api.crud import modeles

router = APIRouter(tags=["Évaluation"])
journal = logging.getLogger("api")


@router.get("/evaluation/{run_id}")
def lire_evaluation(run_id: str, utilisateur: str = Depends(utilisateur_courant)):
    """
    Renvoie le seuil et les métriques du test enregistrés dans MLflow pour ce
    modèle. Ils sont calculés par le worker (page Inférence).

    "seuil" et "test" valent null tant que le calcul correspondant n'a pas été fait.
    """
    try:
        modeles.verifier_proprietaire(run_id, utilisateur)
        return modeles.lire_evaluation(run_id)
    except PermissionError as erreur:
        raise HTTPException(status_code=403, detail=str(erreur))
    except FileNotFoundError as erreur:
        # Le détail va dans le journal de l'API, pas dans la réponse
        journal.warning("Introuvable : %s", erreur)
        raise HTTPException(status_code=404, detail="Modèle introuvable.")
