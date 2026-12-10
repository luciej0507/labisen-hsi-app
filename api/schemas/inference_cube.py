"""
api/schemas/inference_cube.py

La demande envoyée par Streamlit pour analyser un cube entier.
FastAPI vérifie automatiquement ces champs : une demande incorrecte
est refusée avec une erreur 422.
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class DemandeCube(BaseModel):
    """Le cube à analyser : le dataset est celui du modèle (lu dans MLflow)."""

    # Seules ces trois valeurs sont acceptées
    split: Literal["train", "val", "test"] = Field(default="test", description="train, val ou test")
    # Lettres, chiffres, "_", "-", ".", espaces et parenthèses : pas de "/" dans le nom
    nom_cube: str = Field(
        min_length=1,
        max_length=200,
        pattern=r"^[\w().\- ]+$",
        description="Nom du cube sans extension, par exemple UseCase_1_(Avoine1)_Anomaly_Easy_L9_8",
    )

    @field_validator("nom_cube")
    @classmethod
    def sans_remontee_de_dossier(cls, nom: str) -> str:
        """Refuse ".." : un nom de cube ne remonte jamais dans les dossiers."""
        if ".." in nom:
            raise ValueError("Nom de cube incorrect.")
        return nom
