"""api/routers/patches.py : la route qui analyse un patch avec un modèle."""

from fastapi import APIRouter, Depends, HTTPException

from api.auth import utilisateur_courant
from api.crud import modeles
from api.schemas.patch import DemandePatch

router = APIRouter(tags=["Inférence"])


@router.post("/predire_patch")
def predire_patch(demande: DemandePatch, utilisateur: str = Depends(utilisateur_courant)):
    """Calcule le score, la décision et la carte d'anomalie d'un patch."""
    try:
        modeles.verifier_proprietaire(demande.run_id, utilisateur)
        return modeles.predire_patch(demande)
    except PermissionError as erreur:
        raise HTTPException(status_code=403, detail=str(erreur))
    except ValueError as erreur:
        # Demande incorrecte (index trop grand, dataset interdit...)
        raise HTTPException(status_code=422, detail=str(erreur))
    except FileNotFoundError as erreur:
        # Modèle ou CSV introuvable
        raise HTTPException(status_code=404, detail=str(erreur))
