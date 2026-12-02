"""
api/main.py

API d'inférence FastAPI : Streamlit envoie une demande (quel modèle, quel
patch, quel seuil) et l'API répond avec le score et la carte d'anomalie.
Elle sait aussi calculer le seuil optimisé d'un modèle (api/seuils.py).

Lancer en local (depuis la racine du projet) :
    uvicorn api.main:app --reload --port 8000

La documentation interactive est générée automatiquement :
    http://localhost:8000/docs
"""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from api import inference, seuils

app = FastAPI(
    title="API d'inférence HSI",
    description="Calcule le score d'anomalie de patches hyperspectraux avec un modèle suivi par MLflow.",
)


class DemandePatch(BaseModel):
    """Les informations envoyées par Streamlit pour analyser un patch."""

    run_id: str = Field(description="Identifiant du run MLflow qui contient le modèle")
    dataset: str = Field(description="Chemin du dataset (dans le dossier des datasets)")
    split: str = Field(default="test", description="train, val ou test")
    format_patches: str = Field(description="Format des patches, par exemple w1_h100_sl1_sc80")
    fraction: int = Field(default=100, description="Fraction du CSV en pourcentage")
    index: int = Field(default=0, ge=0, description="Numéro de la ligne du patch dans le CSV")
    seuil: float | None = Field(
        default=None,
        description="Seuil de décision (ANORMAL si le score est supérieur ou égal). "
                    "Facultatif : sans seuil, l'API prend celui enregistré dans MLflow.",
    )


@app.get("/health")
def health():
    """Indique que l'API répond, et si un GPU est disponible."""
    try:
        import torch

        gpu = torch.cuda.is_available()
    except ImportError:
        gpu = None    # torch n'est pas installé (ex. : tests)
    return {"statut": "ok", "gpu_disponible": gpu}


@app.post("/predire_patch")
def predire_patch(demande: DemandePatch):
    """Calcule le score, la décision et la carte d'anomalie d'un patch."""
    try:
        seuil = demande.seuil
        if seuil is None:
            # Pas de seuil donné : on prend celui enregistré avec le modèle
            stocke = seuils.lire_seuil_stocke(demande.run_id)
            if stocke is None:
                raise ValueError(
                    "Aucun seuil pour ce modèle : donne un seuil, ou calcule-le "
                    "d'abord avec POST /seuil/{run_id}/calculer."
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
    except ValueError as erreur:
        # Demande incorrecte (index trop grand, dataset interdit...)
        raise HTTPException(status_code=422, detail=str(erreur))
    except FileNotFoundError as erreur:
        # Modèle ou CSV introuvable
        raise HTTPException(status_code=404, detail=str(erreur))


@app.post("/seuil/{run_id}/calculer", status_code=202)
def calculer_seuil(run_id: str):
    """
    Lance le calcul du seuil optimisé du modèle, sur tout le CSV train du run.

    Le calcul est long (environ 20 minutes pour 350 000 patches) : l'API répond
    tout de suite, et on suit l'avancement avec GET /seuil/{run_id}.
    """
    try:
        return seuils.lancer_calcul(run_id)
    except ValueError as erreur:
        raise HTTPException(status_code=422, detail=str(erreur))
    except FileNotFoundError as erreur:
        raise HTTPException(status_code=404, detail=str(erreur))
    except RuntimeError as erreur:
        # Un autre calcul est déjà en cours
        raise HTTPException(status_code=409, detail=str(erreur))


@app.get("/seuil/{run_id}")
def lire_seuil(run_id: str):
    """Renvoie le seuil enregistré dans MLflow et l'avancement du calcul éventuel."""
    try:
        return seuils.lire_etat(run_id)
    except FileNotFoundError as erreur:
        raise HTTPException(status_code=404, detail=str(erreur))
