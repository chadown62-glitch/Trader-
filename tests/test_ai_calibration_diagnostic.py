"""Diagnostic de calibration de l'entraîneur : une pente de Platt négative (classement inversé sur la période de
calibration) est signalée, l'AUC brute est publiée à côté de l'AUC calibrée, et rien d'autre ne change (aucun réseau)."""

import numpy as np
import pandas as pd

from sentinelle.ai.labeling import MODEL_COLUMNS
from sentinelle.ai.trainer import train_walk_forward

STEP = 14_400_000


def _cand(flip: bool, n=1500, seed=11):
    """Gain lié à la première caractéristique ; si flip, le lien s'inverse pendant la période de calibration."""
    rng = np.random.default_rng(seed)
    t = 1_600_000_000_000 + STEP * np.arange(n)
    X = pd.DataFrame(rng.normal(size=(n, len(MODEL_COLUMNS))), columns=MODEL_COLUMNS)
    frac = np.arange(n) / (n - 1)
    sign = np.where(flip & (frac >= 0.49) & (frac < 0.63), -1.0, 1.0)  # calibration : 48 % → 64 % de la période
    r = np.where(sign * X[MODEL_COLUMNS[0]].to_numpy() + rng.normal(0, 0.7, n) > 0, 2.0, -1.0)
    return pd.concat([X, pd.DataFrame({"symbol": "A/USDC", "strategy": "trend_follow", "decision_ts": t, "exit_ts": t + STEP,
                                       "outcome": np.where(r > 0, "target", "stop"), "outcome_r": r})], axis=1)


def test_an_inverted_calibration_is_reported_with_the_raw_auc_beside_the_calibrated_one():
    res = train_walk_forward(_cand(flip=True), "4h", recipe="prudent", with_importance=False)
    rep = res.report
    assert rep["calibration_fit"]["inverted"] and rep["calibration_fit"]["slope"] < 0
    assert rep["calibration_fit"]["auc_raw"] < 0.3  # le modèle classait à l'envers pendant la calibration
    hold = rep["holdout"]
    assert hold["auc_raw"] > 0.7 and abs(hold["auc"] - (1 - hold["auc_raw"])) < 1e-9  # la calibration retourne le classement
    assert abs(rep["oos_auc"] - (1 - rep["oos_auc_raw"])) < 1e-9
    assert any(r.startswith("Calibration inversée") for r in res.reasons)
    assert rep["summary"]["calibration_inverted"] is True and rep["summary"]["auc_raw"] == hold["auc_raw"]


def test_a_stable_model_is_not_flagged_and_its_raw_and_calibrated_auc_agree():
    res = train_walk_forward(_cand(flip=False), "4h", recipe="prudent", with_importance=False)
    rep = res.report
    assert not rep["calibration_fit"]["inverted"] and rep["calibration_fit"]["slope"] > 0
    assert abs(rep["holdout"]["auc"] - rep["holdout"]["auc_raw"]) < 1e-9 and rep["holdout"]["auc_raw"] > 0.7
    assert not any(r.startswith("Calibration inversée") for r in res.reasons)
    assert rep["summary"]["calibration_inverted"] is False


def test_the_diagnostic_does_not_neutralise_the_calibration():
    """Le correctif éventuel (repli sur le taux de base) est soumis à préenregistrement : ici, la pente négative est gardée."""
    res = train_walk_forward(_cand(flip=True), "4h", recipe="prudent", with_importance=False)
    m = res.eval_model
    assert m.calib == (res.report["calibration_fit"]["slope"], res.report["calibration_fit"]["intercept"])
    p = m.calibrate(np.array([0.2, 0.5, 0.8]))
    assert p[0] > p[1] > p[2]  # probabilités toujours décroissantes avec le score brut, comme avant ce diagnostic
    assert res.verdict == res.report["summary"]["verdict"] and res.ok == (res.verdict == "validé")
