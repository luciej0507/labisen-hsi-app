"""
modules/api_client.py

Appels de l'application Streamlit vers l'API d'inférence.

À chaque appel, on fabrique un jeton JWT tout neuf avec le nom de l'utilisateur
connecté : il n'y a donc rien à stocker ni à renouveler, et le jeton n'est
jamais expiré au moment de l'envoi. Le jeton reste côté serveur : le
navigateur de l'utilisateur ne le voit pas.

Ce module n'importe jamais Streamlit. Quand l'API répond par une erreur ou ne
répond pas, les fonctions lèvent une ErreurApi dont le message est prêt à
être affiché à l'utilisateur.
"""

import requests

from api.auth import creer_token
from modules.config import API_URL

# Secondes d'attente maximum. Le premier appel de /predire_patch est long :
# l'API charge le modèle depuis MLflow.
DELAI_COURT = 5
DELAI_LONG = 120


class ErreurApi(Exception):
    """Une erreur de l'API, avec un message à afficher à l'utilisateur."""


def appeler_api(methode: str, chemin: str, utilisateur: str, donnees=None, delai=DELAI_COURT):
    """
    Envoie une demande à l'API avec un jeton neuf, et renvoie la réponse (JSON).

    Lève ErreurApi si l'API ne répond pas ou renvoie une erreur.
    """
    # Un jeton neuf à chaque appel (le renouvellement de l'authentification)
    try:
        jeton = creer_token(utilisateur)
    except RuntimeError as erreur:
        raise ErreurApi(f"Authentification impossible : {erreur}")

    try:
        reponse = requests.request(
            methode,
            API_URL + chemin,
            json=donnees,
            headers={"Authorization": f"Bearer {jeton}"},
            timeout=delai,
        )
    except requests.exceptions.RequestException:
        raise ErreurApi("L'API ne répond pas. Réessayez dans un instant ou prévenez l'administrateur.")

    if reponse.status_code == 200:
        return reponse.json()

    # Erreur 500 ou plus : c'est un problème de l'API, pas de la demande
    if reponse.status_code >= 500:
        raise ErreurApi(
            f"Erreur interne de l'API (code {reponse.status_code}). Prévenez l'administrateur."
        )

    # L'API explique l'erreur dans "detail" (un texte, ou une liste pour un 422 de FastAPI)
    try:
        detail = reponse.json().get("detail")
    except ValueError:
        detail = None
    if not isinstance(detail, str):
        detail = "Demande incorrecte."
    raise ErreurApi(f"{detail} (code {reponse.status_code})")


def api_disponible() -> bool:
    """Indique si l'API répond sur /health (route sans jeton)."""
    try:
        return requests.get(API_URL + "/health", timeout=DELAI_COURT).status_code == 200
    except requests.exceptions.RequestException:
        return False


def lire_evaluation(run_id: str, utilisateur: str) -> dict:
    """Lit le seuil et les métriques du test d'un modèle (route /evaluation)."""
    return appeler_api("GET", f"/evaluation/{run_id}", utilisateur)


def predire_patch(utilisateur, run_id, dataset, format_patches, index, split="test", fraction=100) -> dict:
    """
    Demande le score d'un patch à l'API (route /predire_patch).

    Le seuil n'est pas envoyé : l'API prend celui enregistré avec le modèle.
    """
    demande = {
        "run_id": run_id,
        "dataset": dataset,
        "split": split,
        "format_patches": format_patches,
        "fraction": fraction,
        "index": index,
    }
    return appeler_api("POST", "/predire_patch", utilisateur, donnees=demande, delai=DELAI_LONG)
