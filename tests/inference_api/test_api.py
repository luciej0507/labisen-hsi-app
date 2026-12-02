"""
tests/inference_api/test_api.py : tests de l'API d'inférence (api/).

Aucun modèle n'est chargé et aucun GPU n'est utilisé : le calcul de
inference.predire_patch est remplacé par un faux résultat. On vérifie
seulement que l'API répond correctement.
"""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import inference, seuils
from api.main import app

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
    monkeypatch.setattr(seuils, "lire_seuil_stocke", lambda run_id: {"seuil": -0.1528})
    demande = {cle: valeur for cle, valeur in DEMANDE.items() if cle != "seuil"}

    assert client.post("/predire_patch", json=demande).status_code == 200
    assert recu["seuil"] == -0.1528


def test_predire_patch_sans_seuil_nulle_part(monkeypatch):
    """Ni seuil dans la demande ni seuil dans MLflow : erreur 422 qui explique quoi faire."""
    monkeypatch.setattr(seuils, "lire_seuil_stocke", lambda run_id: None)
    demande = {cle: valeur for cle, valeur in DEMANDE.items() if cle != "seuil"}

    reponse = client.post("/predire_patch", json=demande)
    assert reponse.status_code == 422
    assert "calculer" in reponse.json()["detail"]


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
# Fonctions de api/inference.py qui n'ont pas besoin de torch
# ---------------------------------------------------------------------------

def test_verifier_dataset_accepte_un_dossier_autorise(monkeypatch, tmp_path):
    """Un dataset situé dans DATASETS_PATH est accepté."""
    monkeypatch.setattr(inference, "DATASETS_PATH", str(tmp_path))
    dataset = tmp_path / "mon_dataset"
    assert inference.verifier_dataset(dataset) == dataset.resolve()


def test_verifier_dataset_refuse_un_dossier_interdit(monkeypatch, tmp_path):
    """Un chemin hors de DATASETS_PATH est refusé."""
    autorise = tmp_path / "datasets"
    autorise.mkdir()
    monkeypatch.setattr(inference, "DATASETS_PATH", str(autorise))
    with pytest.raises(ValueError):
        inference.verifier_dataset("/etc")


def test_verifier_dataset_refuse_le_retour_en_arriere(monkeypatch, tmp_path):
    """Le piège "../" pour sortir du dossier autorisé est refusé."""
    autorise = tmp_path / "datasets"
    autorise.mkdir()
    monkeypatch.setattr(inference, "DATASETS_PATH", str(autorise))
    with pytest.raises(ValueError):
        inference.verifier_dataset(autorise / ".." / "secret")


def test_csv_absolu_rend_les_chemins_absolus(monkeypatch, tmp_path):
    """Les chemins relatifs du CSV sont complétés avec la racine des patches."""
    monkeypatch.setattr(inference, "DOSSIER_CSV_TEMP", tmp_path / "temp")
    csv = tmp_path / "test.csv"
    pd.DataFrame({
        "path_dat": ["HSI/a.dat", "/deja/absolu/b.dat"],
        "path_npy": ["HSI/a.npy", "/deja/absolu/b.npy"],
        "index": [0, 1],
        "label": [0, 1],
    }).to_csv(csv, index=False)

    copie = inference.csv_absolu(csv, tmp_path / "racine")

    df = pd.read_csv(copie)
    assert df["path_dat"][0] == str(tmp_path / "racine" / "HSI" / "a.dat")
    # Un chemin déjà absolu reste inchangé
    assert df["path_dat"][1] == "/deja/absolu/b.dat"
