"""
tests/inference_api/test_api.py : tests de l'API d'inférence (api/).

Aucun modèle n'est chargé et aucun GPU n'est utilisé : le calcul de
inference.predire_patch est remplacé par un faux résultat. On vérifie
seulement que l'API répond correctement.
"""

from fastapi.testclient import TestClient

from api import inference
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


def test_health():
    """La route /health répond "ok"."""
    reponse = client.get("/health")
    assert reponse.status_code == 200
    assert reponse.json()["statut"] == "ok"


def test_predire_patch_ok(monkeypatch):
    """Une demande valide renvoie le résultat du calcul."""
    monkeypatch.setattr(inference, "predire_patch", lambda **kwargs: {"score": 1.5})
    reponse = client.post("/predire_patch", json=DEMANDE)
    assert reponse.status_code == 200
    assert reponse.json() == {"score": 1.5}


def test_predire_patch_valeurs_par_defaut(monkeypatch):
    """split vaut "test", fraction vaut 100 et index vaut 0 si on ne les donne pas."""
    recu = {}
    monkeypatch.setattr(inference, "predire_patch", lambda **kwargs: recu.update(kwargs) or {})
    client.post("/predire_patch", json=DEMANDE)
    assert recu["split"] == "test"
    assert recu["fraction"] == 100
    assert recu["index"] == 0


def test_predire_patch_demande_incomplete():
    """Sans run_id, FastAPI refuse la demande (422)."""
    demande = {cle: valeur for cle, valeur in DEMANDE.items() if cle != "run_id"}
    assert client.post("/predire_patch", json=demande).status_code == 422


def test_predire_patch_seuil_pris_dans_mlflow(monkeypatch):
    """Sans seuil dans la demande, l'API utilise celui enregistré dans MLflow."""
    recu = {}
    monkeypatch.setattr(inference, "predire_patch", lambda **kwargs: recu.update(kwargs) or {})
    monkeypatch.setattr(mlflow_run, "lire_seuil_stocke", lambda run_id: {"seuil": -0.1528})
    demande = {cle: valeur for cle, valeur in DEMANDE.items() if cle != "seuil"}

    assert client.post("/predire_patch", json=demande).status_code == 200
    assert recu["seuil"] == -0.1528


def test_predire_patch_sans_seuil_nulle_part(monkeypatch):
    """Ni seuil dans la demande ni seuil dans MLflow : erreur 422 qui explique quoi faire."""
    monkeypatch.setattr(mlflow_run, "lire_seuil_stocke", lambda run_id: None)
    demande = {cle: valeur for cle, valeur in DEMANDE.items() if cle != "seuil"}

    reponse = client.post("/predire_patch", json=demande)
    assert reponse.status_code == 422
    assert "page Inférence" in reponse.json()["detail"]


def test_predire_patch_index_negatif():
    """Un index négatif est refusé (422)."""
    assert client.post("/predire_patch", json={**DEMANDE, "index": -1}).status_code == 422


def test_predire_patch_valeur_incorrecte(monkeypatch):
    """Une ValueError du calcul devient une erreur 422."""
    def calcul(**kwargs):
        raise ValueError("index trop grand")

    monkeypatch.setattr(inference, "predire_patch", calcul)
    reponse = client.post("/predire_patch", json=DEMANDE)
    assert reponse.status_code == 422
    assert "index trop grand" in reponse.json()["detail"]


def test_predire_patch_introuvable(monkeypatch):
    """Une FileNotFoundError du calcul devient une erreur 404."""
    def calcul(**kwargs):
        raise FileNotFoundError("CSV introuvable")

    monkeypatch.setattr(inference, "predire_patch", calcul)
    assert client.post("/predire_patch", json=DEMANDE).status_code == 404


# ---------------------------------------------------------------------------
# GET /evaluation/{run_id}
# ---------------------------------------------------------------------------

def test_evaluation_ok(monkeypatch):
    """La route renvoie ce que lit mlflow_run (seuil et test)."""
    resultat = {"run_id": "abc123", "seuil": {"seuil": -0.42}, "test": None}
    monkeypatch.setattr(mlflow_run, "lire_evaluation_stockee", lambda run_id: resultat)

    reponse = client.get("/evaluation/abc123")

    assert reponse.status_code == 200
    assert reponse.json() == resultat


def test_evaluation_run_introuvable(monkeypatch):
    """Un run inconnu donne une erreur 404."""
    def lecture(run_id):
        raise FileNotFoundError("Run MLflow introuvable : inconnu")

    monkeypatch.setattr(mlflow_run, "lire_evaluation_stockee", lecture)

    reponse = client.get("/evaluation/inconnu")

    assert reponse.status_code == 404
    assert "introuvable" in reponse.json()["detail"]


def test_les_anciennes_routes_du_seuil_n_existent_plus():
    """Le calcul du seuil se fait dans le worker : l'API n'a plus ces routes."""
    assert client.post("/seuil/run1/calculer").status_code == 404
    assert client.get("/seuil/run1").status_code == 404