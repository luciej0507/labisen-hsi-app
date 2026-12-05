"""
api/main.py

API d'inférence FastAPI : Streamlit envoie une demande (quel modèle, quel
patch, quel seuil) et l'API répond avec le score et la carte d'anomalie.

L'API ne fait que ce qui doit être instantané : le calcul d'un patch. Les
calculs longs (seuil optimisé, test sur tout un CSV) sont faits par le worker,
qui enregistre le résultat dans MLflow. L'API se contente de le lire.

Trois routes :
    GET  /health                   l'API répond-elle ?
    POST /predire_patch            score, décision et carte d'anomalie d'un patch
    GET  /evaluation/{run_id}      seuil et métriques du test enregistrés dans MLflow

L'API tourne sur le processeur (sans GPU) : un seul patch à la fois, c'est
assez rapide, et le GPU reste libre pour les entraînements.

Lancer en local (depuis la racine du projet) :
    uvicorn api.main:app --reload --port 8000

La documentation interactive est générée automatiquement :
    http://localhost:8000/docs
"""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from api import inference
from modules.apprentissage.evaluation import mlflow_run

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
    except ValueError as erreur:
        # Demande incorrecte (index trop grand, dataset interdit...)
        raise HTTPException(status_code=422, detail=str(erreur))
    except FileNotFoundError as erreur:
        # Modèle ou CSV introuvable
        raise HTTPException(status_code=404, detail=str(erreur))


@app.get("/evaluation/{run_id}")
def lire_evaluation(run_id: str):
    """
    Renvoie le seuil et les métriques du test enregistrés dans MLflow pour ce
    modèle. Ils sont calculés par le worker (page Inférence).

    "seuil" et "test" valent null tant que le calcul correspondant n'a pas été fait.
    """
    try:
        return mlflow_run.lire_evaluation_stockee(run_id)
    except FileNotFoundError as erreur:
        raise HTTPException(status_code=404, detail=str(erreur))