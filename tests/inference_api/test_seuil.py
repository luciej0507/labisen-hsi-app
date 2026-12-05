"""
tests/evaluation/test_seuil.py : tests de meilleur_seuil et seuil_est_degenere
(modules/apprentissage/evaluation/seuil.py).
"""

import numpy as np
import pytest

from modules.apprentissage.evaluation import seuil


def test_seuil_degenere_quand_il_est_au_plus_bas():
    """Un seuil égal au plus petit score déclare tous les patches anormaux."""
    assert seuil.seuil_est_degenere([0.1, 0.2, 0.3], 0.1) is True


def test_seuil_non_degenere():
    """Un seuil au milieu des scores laisse des patches normaux."""
    assert seuil.seuil_est_degenere([0.1, 0.2, 0.3], 0.2) is False


def test_seuil_degenere_avec_scores_negatifs():
    """Les scores de FastFlow sont négatifs : le test fonctionne aussi."""
    assert seuil.seuil_est_degenere([-0.5, -0.4, -0.3], -0.5) is True
    assert seuil.seuil_est_degenere([-0.5, -0.4, -0.3], -0.4) is False


def test_meilleur_seuil_donne_un_seuil_degenere_si_le_modele_separe_mal():
    """
    Les scores des anormaux (1) et des normaux (0) sont mélangés : le meilleur
    F1 est obtenu en déclarant tout anormal, et le seuil est signalé.
    """
    scores = [0.1, 0.2, 0.3, 0.4]
    labels = [1, 0, 1, 0]

    resultat = seuil.meilleur_seuil(scores, labels)

    assert resultat["seuil"] == 0.1
    assert seuil.seuil_est_degenere(scores, resultat["seuil"]) is True


def test_meilleur_seuil_separation_parfaite():
    """Les anormaux ont tous un score plus grand que les normaux : F1 = 1."""
    scores = [0.1, 0.2, 0.3, 0.8, 0.9]
    labels = [0, 0, 0, 1, 1]

    resultat = seuil.meilleur_seuil(scores, labels)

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

    resultat = seuil.meilleur_seuil(scores, labels)

    assert resultat["seuil"] == 0.6
    assert resultat["f1"] == pytest.approx(0.8)
    assert resultat["precision"] == pytest.approx(2 / 3)
    assert resultat["rappel"] == pytest.approx(1.0)


def test_meilleur_seuil_scores_negatifs():
    """Les scores de FastFlow sont négatifs : le calcul fonctionne aussi."""
    scores = [-0.5, -0.45, -0.40, -0.30]
    labels = [0, 0, 1, 1]

    assert seuil.meilleur_seuil(scores, labels)["seuil"] == -0.40


def test_meilleur_seuil_scores_identiques():
    """Des scores identiques sont traités ensemble (on ne coupe pas au milieu)."""
    scores = [0.5, 0.5, 0.5, 0.9]
    labels = [0, 1, 0, 1]

    resultat = seuil.meilleur_seuil(scores, labels)

    # Seuil 0.9 : 1 anormal sur 2 trouvé, aucune fausse alarme -> F1 = 0.667
    # Seuil 0.5 : 2 anormaux sur 2, 2 fausses alarmes -> F1 = 0.667 aussi.
    # Égalité : on garde le seuil le plus bas.
    assert resultat["seuil"] == 0.5


def test_meilleur_seuil_refuse_une_seule_classe():
    """Sans patches anormaux (ou sans patches normaux), le seuil n'a pas de sens."""
    with pytest.raises(ValueError):
        seuil.meilleur_seuil([0.1, 0.2], [0, 0])
    with pytest.raises(ValueError):
        seuil.meilleur_seuil([0.1, 0.2], [1, 1])


def test_meilleur_seuil_gros_tableau():
    """Sur 100 000 patches, le résultat est cohérent (et le calcul rapide)."""
    hasard = np.random.default_rng(0)
    labels = hasard.integers(0, 2, 100_000)
    scores = hasard.normal(labels * 1.0, 1.0)    # les anormaux ont des scores plus hauts

    resultat = seuil.meilleur_seuil(scores, labels)

    assert 0 < resultat["f1"] <= 1
    assert resultat["rappel"] > 0.5