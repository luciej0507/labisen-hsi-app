"""
tests/inference_api/test_api.py : tests de l'API d'inférence (api/).

Aucun modèle n'est chargé, MLflow n'est pas utilisé et aucun GPU n'est
nécessaire : les fonctions qui font le vrai travail sont remplacées par de
faux résultats. On vérifie seulement que l'API répond correctement.
"""

import pytest
from fastapi.testclient import TestClient

from api import inference
from api.auth import creer_token
from api.crud import modeles
from api.main import app
from modules.apprentissage.evaluation import mlflow_run

client = TestClient(app)

# Une demande valide, réutilisée dans plusieurs tests
DEMANDE = {
    "run_id": "abc123",
    "dataset": "/datasets/mon_dataset",
    "format_patches": "w1_h100_sl1_sc80",
    "seuil": -0.42,
}


@pytest.fixture(autouse=True)
def preparer(monkeypatch):
    """Avant chaque test : une clé secrète, et un modèle qui appartient à "alice"."""
    monkeypatch.setenv("JWT_SECRET", "cle_de_test_assez_longue_pour_hs256_32_octets")
    monkeypatch.setattr(modeles, "verifier_proprietaire", lambda run_id, utilisateur: None)
    monkeypatch.setattr(modeles, "verifier_dataset", lambda run_id, dataset: None)


@pytest.fixture
def entete():
    """L'en-tête d'authentification d'un utilisateur connecté."""
    return {"Authorization": f"Bearer {creer_token('alice')}"}


# ---------------------------------------------------------------------------
# GET / et GET /health
# ---------------------------------------------------------------------------

def test_racine():
    """La route racine répond, mais n'apparaît pas dans la documentation."""
    assert client.get("/").status_code == 200
    assert "/" not in client.get("/openapi.json").json()["paths"]


def test_health():
    """La route /health répond "ok", sans jeton."""
    reponse = client.get("/health")
    assert reponse.status_code == 200
    assert reponse.json()["statut"] == "ok"


# ---------------------------------------------------------------------------
# POST /predire_patch
# ---------------------------------------------------------------------------

def test_predire_patch_ok(monkeypatch, entete):
    """Une demande valide renvoie le résultat du calcul."""
    monkeypatch.setattr(inference, "predire_patch", lambda **kwargs: {"score": 1.5})
    reponse = client.post("/predire_patch", json=DEMANDE, headers=entete)
    assert reponse.status_code == 200
    assert reponse.json() == {"score": 1.5}


def test_predire_patch_valeurs_par_defaut(monkeypatch, entete):
    """split vaut "test", fraction vaut 100 et index vaut 0 si on ne les donne pas."""
    recu = {}
    monkeypatch.setattr(inference, "predire_patch", lambda **kwargs: recu.update(kwargs) or {})
    client.post("/predire_patch", json=DEMANDE, headers=entete)
    assert recu["split"] == "test"
    assert recu["fraction"] == 100
    assert recu["index"] == 0


def test_predire_patch_demande_incomplete(entete):
    """Sans run_id, FastAPI refuse la demande (422)."""
    demande = {cle: valeur for cle, valeur in DEMANDE.items() if cle != "run_id"}
    assert client.post("/predire_patch", json=demande, headers=entete).status_code == 422


def test_predire_patch_seuil_pris_dans_mlflow(monkeypatch, entete):
    """Sans seuil dans la demande, l'API utilise celui enregistré dans MLflow."""
    recu = {}
    monkeypatch.setattr(inference, "predire_patch", lambda **kwargs: recu.update(kwargs) or {})
    monkeypatch.setattr(mlflow_run, "lire_seuil_stocke", lambda run_id: {"seuil": -0.1528})
    demande = {cle: valeur for cle, valeur in DEMANDE.items() if cle != "seuil"}

    assert client.post("/predire_patch", json=demande, headers=entete).status_code == 200
    assert recu["seuil"] == -0.1528


def test_predire_patch_sans_seuil_nulle_part(monkeypatch, entete):
    """Ni seuil dans la demande ni seuil dans MLflow : erreur 422 qui explique quoi faire."""
    monkeypatch.setattr(mlflow_run, "lire_seuil_stocke", lambda run_id: None)
    demande = {cle: valeur for cle, valeur in DEMANDE.items() if cle != "seuil"}

    reponse = client.post("/predire_patch", json=demande, headers=entete)
    assert reponse.status_code == 422
    assert "page Inférence" in reponse.json()["detail"]


def test_predire_patch_index_negatif(entete):
    """Un index négatif est refusé (422)."""
    reponse = client.post("/predire_patch", json={**DEMANDE, "index": -1}, headers=entete)
    assert reponse.status_code == 422


def test_predire_patch_split_interdit(entete):
    """Un split autre que train, val ou test est refusé (422)."""
    reponse = client.post("/predire_patch", json={**DEMANDE, "split": "autre"}, headers=entete)
    assert reponse.status_code == 422


def test_predire_patch_format_avec_chemin(entete):
    """Un format qui contient "../" est refusé (422) : il pourrait sortir du dataset."""
    reponse = client.post(
        "/predire_patch", json={**DEMANDE, "format_patches": "../../secret"}, headers=entete
    )
    assert reponse.status_code == 422


def test_predire_patch_valeur_incorrecte(monkeypatch, entete):
    """Une ValueError du calcul devient une erreur 422."""
    def calcul(**kwargs):
        raise ValueError("index trop grand")

    monkeypatch.setattr(inference, "predire_patch", calcul)
    reponse = client.post("/predire_patch", json=DEMANDE, headers=entete)
    assert reponse.status_code == 422
    assert "index trop grand" in reponse.json()["detail"]


def test_predire_patch_introuvable(monkeypatch, entete):
    """Une FileNotFoundError du calcul devient une erreur 404."""
    def calcul(**kwargs):
        raise FileNotFoundError("CSV introuvable")

    monkeypatch.setattr(inference, "predire_patch", calcul)
    assert client.post("/predire_patch", json=DEMANDE, headers=entete).status_code == 404


def test_erreur_404_sans_detail_interne(monkeypatch, entete):
    """Le message d'une erreur 404 ne révèle ni chemin du serveur ni détail de MLflow."""
    def calcul(**kwargs):
        raise FileNotFoundError("CSV introuvable : /mnt/secret/dataset/fichier.csv")

    monkeypatch.setattr(inference, "predire_patch", calcul)
    reponse = client.post("/predire_patch", json=DEMANDE, headers=entete)

    assert reponse.status_code == 404
    assert "/mnt" not in reponse.json()["detail"]


# ---------------------------------------------------------------------------
# GET /evaluation/{run_id}
# ---------------------------------------------------------------------------

def test_evaluation_ok(monkeypatch, entete):
    """La route renvoie ce que lit mlflow_run (seuil et test)."""
    resultat = {"run_id": "abc123", "seuil": {"seuil": -0.42}, "test": None}
    monkeypatch.setattr(mlflow_run, "lire_evaluation_stockee", lambda run_id: resultat)

    reponse = client.get("/evaluation/abc123", headers=entete)

    assert reponse.status_code == 200
    assert reponse.json() == resultat


def test_evaluation_run_introuvable(monkeypatch, entete):
    """Un run inconnu donne une erreur 404."""
    def lecture(run_id):
        raise FileNotFoundError("Run MLflow introuvable : inconnu")

    monkeypatch.setattr(mlflow_run, "lire_evaluation_stockee", lecture)

    reponse = client.get("/evaluation/inconnu", headers=entete)

    assert reponse.status_code == 404
    assert "introuvable" in reponse.json()["detail"]
    assert "inconnu" not in reponse.json()["detail"]    # pas de détail interne


def test_les_anciennes_routes_du_seuil_n_existent_plus():
    """Le calcul du seuil se fait dans le worker : l'API n'a plus ces routes."""
    assert client.post("/seuil/run1/calculer").status_code == 404
    assert client.get("/seuil/run1").status_code == 404
