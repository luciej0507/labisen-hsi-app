"""api/routers/patches.py : la route qui analyse un patch avec un modèle."""

import logging

from fastapi import APIRouter, Depends, HTTPException

from api.auth import utilisateur_courant
from api.crud import modeles
from api.schemas.patch import DemandePatch

router = APIRouter(tags=["Inférence"])
journal = logging.getLogger("api")


@router.post("/predire_patch")
def predire_patch(demande: DemandePatch, utilisateur: str = Depends(utilisateur_courant)):
    """Calcule le score, la décision et la carte d'anomalie d'un patch."""
    try:
        modeles.verifier_proprietaire(demande.run_id, utilisateur)
        modeles.verifier_dataset(demande.run_id, demande.dataset)
        return modeles.predire_patch(demande)
    except PermissionError as erreur:
        raise HTTPException(status_code=403, detail=str(erreur))
    except ValueError as erreur:
        # Demande incorrecte (index trop grand, dataset interdit...)
        raise HTTPException(status_code=422, detail=str(erreur))
    except FileNotFoundError as erreur:
        # Le détail (chemins du serveur, erreur de MLflow) va dans le journal de
        # l'API, pas dans la réponse : l'utilisateur n'a pas à le voir
        journal.warning("Introuvable : %s", erreur)
        raise HTTPException(status_code=404, detail="Modèle, dataset ou fichier introuvable.")
