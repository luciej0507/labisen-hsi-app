"""
api/main.py

Point d'entrée de l'API d'inférence HSI : Streamlit envoie une demande (quel
modèle, quel patch) et l'API répond avec le score et la carte d'anomalie.

Les routes sont rangées dans le dossier routers/ :
    GET  /health                   l'API répond-elle ? (sans jeton)
    GET  /evaluation/{run_id}      seuil et métriques du test (jeton)
    POST /predire_patch            analyse d'un patch (jeton)

Un jeton JWT est demandé pour les routes de modèles (voir auth.py) : un
utilisateur ne peut utiliser que ses propres modèles.

L'API tourne sur le processeur (sans GPU). Les calculs longs (seuil, test sur
tout un CSV) sont faits par le worker.

Lancer en local (depuis la racine du projet) :
    uvicorn api.main:app --reload --port 8000

La documentation interactive est générée automatiquement :
    http://localhost:8000/docs
"""

from fastapi import FastAPI

from api.routers import evaluation, patches, sante

# Description des groupes de routes affichés dans la documentation
TAGS = [
    {"name": "Santé", "description": "Vérifier que l'API fonctionne."},
    {"name": "Évaluation", "description": "Lire le seuil et les métriques d'un modèle."},
    {"name": "Inférence", "description": "Calculer le score d'anomalie d'un patch."},
]

DESCRIPTION = """
Cette API expose un modèle de détection d'anomalies entraîné sur des images
hyperspectrales (HSI) et suivi dans MLflow.

**Authentification** : les routes de modèles demandent un jeton JWT dans
l'en-tête `Authorization: Bearer <jeton>`. Le jeton contient le nom de
l'utilisateur et expire au bout de 15 minutes. Chaque utilisateur ne peut
utiliser que ses propres modèles.

**Erreurs** : 401 (jeton absent, invalide ou expiré), 403 (modèle d'un autre
utilisateur, ou dataset qui n'est pas celui du modèle), 404 (modèle, dataset ou fichier
introuvable), 422 (demande incorrecte). Les messages d'erreur ne donnent aucun détail interne.
"""

app = FastAPI(
    title="API d'inférence - SpectraLab.AI",
    description=DESCRIPTION,
    version="1.0.0",
    contact={"name": "LabISEN, projet SpectraLab.AI"},
    openapi_tags=TAGS,
)

# Ajout des routes
app.include_router(sante.router)
app.include_router(evaluation.router)
app.include_router(patches.router)


# Route racine, cachée dans la documentation Swagger
@app.get("/", include_in_schema=False)
def racine():
    """Message d'accueil."""
    return {"message": "API d'inférence HSI", "documentation": "/docs"}
