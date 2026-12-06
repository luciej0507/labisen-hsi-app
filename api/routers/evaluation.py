"""api/routers/evaluation.py : la route qui lit le seuil et les métriques d'un modèle."""

from fastapi import APIRouter, Depends, HTTPException

from api.auth import utilisateur_courant
from api.crud import modeles

router = APIRouter(tags=["Évaluation"])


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
        raise HTTPException(status_code=404, detail=str(erreur))
