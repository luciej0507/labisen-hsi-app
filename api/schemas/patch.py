"""
api/schemas/patch.py

La demande envoyée par Streamlit pour analyser un patch.
FastAPI vérifie automatiquement ces champs : une demande incorrecte
est refusée avec une erreur 422.
"""

from typing import Literal, Optional

from pydantic import BaseModel, Field


class DemandePatch(BaseModel):
    """Les informations nécessaires pour analyser un patch."""

    run_id: str = Field(description="Identifiant du run MLflow qui contient le modèle")
    dataset: str = Field(description="Chemin du dataset (dans le dossier des datasets)")
    # Seules ces trois valeurs sont acceptées
    split: Literal["train", "val", "test"] = Field(default="test", description="train, val ou test")
    # Lettres, chiffres et "_" seulement : pas de "/" ni de ".." dans le chemin
    format_patches: str = Field(
        pattern=r"^[A-Za-z0-9_]+$",
        description="Format des patches, par exemple w1_h100_sl1_sc80",
    )
    fraction: int = Field(default=100, ge=1, le=100, description="Fraction du CSV en pourcentage")
    index: int = Field(default=0, ge=0, description="Numéro de la ligne du patch dans le CSV")
    seuil: Optional[float] = Field(
        default=None,
        description="Seuil de décision. Sans seuil, l'API prend celui enregistré dans MLflow.",
    )
