"""
tests/inference_api/test_seuils.py : tests du calcul du seuil optimisé (api/seuils.py).

Aucun modèle, aucun GPU et aucun serveur MLflow : le calcul des scores et
l'accès à MLflow sont remplacés par de faux résultats.
"""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from api import inference, seuils
from api.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def calculs_vides():
    """Chaque test commence sans aucun calcul en mémoire."""
    seuils._calculs.clear()
    yield
    seuils._calculs.clear()


# ---------------------------------------------------------------------------
# meilleur_seuil : le calcul lui-même
# ---------------------------------------------------------------------------

def test_meilleur_seuil_separation_parfaite():
    """Les anormaux ont tous un score plus grand que les normaux : F1 = 1."""
    scores = [0.1, 0.2, 0.3, 0.8, 0.9]
    labels = [0, 0, 0, 1, 1]

    resultat = seuils.meilleur_seuil(scores, labels)

    # Le seuil est le plus petit score d'un patch anormal
    assert resultat["seuil"] == 0.8
    assert resultat["f1"] == pytest.approx(1.0)
    assert resultat["precision"] == pytest.approx(1.0)
    assert resultat["rappel"] == pytest.approx(1.0)


def test_meilleur_seuil_cas_melange():
    """
    Un normal (0.7) a un score plus grand qu'un anormal (0.6).
    Seuil 0.6 : 2 anormaux trouvés sur 2, 1 fausse alarme -> F1 = 0.8.
    Seuil 0.9 : 1 anormal sur 2, 0 fausse alarme -> F1 = 0.667.
    """
    scores = [0.1, 0.2, 0.6, 0.7, 0.9]
    labels = [0, 0, 1, 0, 1]

    resultat = seuils.meilleur_seuil(scores, labels)

    assert resultat["seuil"] == 0.6
    assert resultat["f1"] == pytest.approx(0.8)
    assert resultat["precision"] == pytest.approx(2 / 3)
    assert resultat["rappel"] == pytest.approx(1.0)


def test_meilleur_seuil_scores_negatifs():
    """Les scores de FastFlow sont négatifs : le calcul fonctionne aussi."""
    scores = [-0.5, -0.45, -0.40, -0.30]
    labels = [0, 0, 1, 1]

    assert seuils.meilleur_seuil(scores, labels)["seuil"] == -0.40


def test_meilleur_seuil_scores_identiques():
    """Des scores identiques sont traités ensemble (on ne coupe pas au milieu)."""
    scores = [0.5, 0.5, 0.5, 0.9]
    labels = [0, 1, 0, 1]

    resultat = seuils.meilleur_seuil(scores, labels)

    # Seuil 0.9 : 1 anormal sur 2 trouvé, aucune fausse alarme -> F1 = 0.667
    # Seuil 0.5 : 2 anormaux sur 2, 2 fausses alarmes -> F1 = 0.667 aussi.
    # Égalité : on garde le seuil le plus bas.
    assert resultat["seuil"] == 0.5


def test_meilleur_seuil_refuse_une_seule_classe():
    """Sans patches anormaux (ou sans patches normaux), le seuil n'a pas de sens."""
    with pytest.raises(ValueError):
        seuils.meilleur_seuil([0.1, 0.2], [0, 0])
    with pytest.raises(ValueError):
        seuils.meilleur_seuil([0.1, 0.2], [1, 1])


def test_meilleur_seuil_gros_tableau():
    """Sur 100 000 patches, le résultat est cohérent (et le calcul rapide)."""
    hasard = np.random.default_rng(0)
    labels = hasard.integers(0, 2, 100_000)
    scores = hasard.normal(labels * 1.0, 1.0)    # les anormaux ont des scores plus hauts

    resultat = seuils.meilleur_seuil(scores, labels)

    assert 0 < resultat["f1"] <= 1
    assert resultat["rappel"] > 0.5


# ---------------------------------------------------------------------------
# Lancement et suivi du calcul (avec de faux scores et un faux MLflow)
# ---------------------------------------------------------------------------

@pytest.fixture
def faux_mlflow(monkeypatch):
    """Remplace tout ce qui touche à MLflow, au disque et au GPU."""
    enregistre = {}

    monkeypatch.setattr(seuils, "preparer_csv_train", lambda run_id: ("/tmp/abs.csv", "/tmp/train.csv"))
    monkeypatch.setattr(seuils, "lire_seuil_stocke", lambda run_id: enregistre.get(run_id))
    monkeypatch.setattr(
        seuils, "ecrire_seuil",
        lambda run_id, resultat, csv, nb: enregistre.update({run_id: resultat}),
    )
    monkeypatch.setattr(inference, "charger_modele", lambda run_id: "faux modèle")
    return enregistre


def test_executer_calcul_enregistre_le_seuil(monkeypatch, faux_mlflow):
    """À la fin du calcul, l'état passe à "termine" et le seuil est enregistré."""
    def faux_scores(modele, csv, progression):
        progression(5, 5)
        return np.array([0.1, 0.2, 0.3, 0.8, 0.9]), np.array([0, 0, 0, 1, 1])

    monkeypatch.setattr(inference, "scores_dataset", faux_scores)
    seuils._calculs["run1"] = {"etat": "en cours", "traites": 0, "total": None,
                               "debut": 0, "fin": None, "message": None}

    seuils._executer_calcul("run1", "/tmp/abs.csv", "/tmp/train.csv")

    assert seuils._calculs["run1"]["etat"] == "termine"
    assert seuils._calculs["run1"]["traites"] == 5
    assert faux_mlflow["run1"]["seuil"] == 0.8


def test_executer_calcul_erreur(monkeypatch, faux_mlflow):
    """Si le calcul échoue, l'état passe à "erreur" avec le message."""
    def echec(modele, csv, progression):
        raise RuntimeError("plus de mémoire GPU")

    monkeypatch.setattr(inference, "scores_dataset", echec)
    seuils._calculs["run1"] = {"etat": "en cours", "traites": 0, "total": None,
                               "debut": 0, "fin": None, "message": None}

    seuils._executer_calcul("run1", "/tmp/abs.csv", "/tmp/train.csv")

    assert seuils._calculs["run1"]["etat"] == "erreur"
    assert "mémoire GPU" in seuils._calculs["run1"]["message"]
    assert "run1" not in faux_mlflow


def test_lancer_calcul_refuse_un_second_calcul(monkeypatch, faux_mlflow):
    """Pendant qu'un calcul tourne, un autre est refusé (RuntimeError)."""
    # Le thread ne fait rien : le calcul reste "en cours"
    monkeypatch.setattr(seuils, "_executer_calcul", lambda *args: None)

    seuils.lancer_calcul("run1")
    with pytest.raises(RuntimeError):
        seuils.lancer_calcul("run2")


def test_lire_etat_pourcentage(faux_mlflow):
    """L'état contient le pourcentage d'avancement et la durée."""
    seuils._calculs["run1"] = {"etat": "en cours", "traites": 50, "total": 200,
                               "debut": 0, "fin": 10, "message": None}

    etat = seuils.lire_etat("run1")

    assert etat["calcul"]["pourcentage"] == 25
    assert etat["calcul"]["duree_secondes"] == 10
    assert etat["seuil"] is None


def test_lire_etat_sans_calcul(faux_mlflow):
    """Sans calcul depuis le démarrage, "calcul" vaut None."""
    assert seuils.lire_etat("run1")["calcul"] is None


# ---------------------------------------------------------------------------
# Les routes
# ---------------------------------------------------------------------------

def test_route_calculer_ok(monkeypatch):
    """POST /seuil/{run_id}/calculer répond 202."""
    monkeypatch.setattr(seuils, "lancer_calcul", lambda run_id: {"run_id": run_id, "calcul": {"etat": "en cours"}})
    reponse = client.post("/seuil/run1/calculer")
    assert reponse.status_code == 202
    assert reponse.json()["calcul"]["etat"] == "en cours"


@pytest.mark.parametrize("erreur, code", [
    (ValueError("paramètre manquant"), 422),
    (FileNotFoundError("run introuvable"), 404),
    (RuntimeError("déjà en cours"), 409),
])
def test_route_calculer_erreurs(monkeypatch, erreur, code):
    """Chaque type d'erreur donne le bon code HTTP."""
    def lancer(run_id):
        raise erreur

    monkeypatch.setattr(seuils, "lancer_calcul", lancer)
    assert client.post("/seuil/run1/calculer").status_code == code


def test_route_lire_seuil(monkeypatch):
    """GET /seuil/{run_id} renvoie l'état."""
    monkeypatch.setattr(seuils, "lire_etat", lambda run_id: {"run_id": run_id, "calcul": None, "seuil": None})
    assert client.get("/seuil/run1").json()["run_id"] == "run1"


def test_route_lire_seuil_run_introuvable(monkeypatch):
    """Un run inconnu donne une erreur 404."""
    def lire(run_id):
        raise FileNotFoundError("run introuvable")

    monkeypatch.setattr(seuils, "lire_etat", lire)
    assert client.get("/seuil/inconnu").status_code == 404
