"""Calibration « stable » de l'IA (option, défaut inchangé) et outillage de sa mesure préenregistrée (aucun réseau)."""

import io
import zipfile

import httpx
import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import stabilite as S
from sentinelle.ai.labeling import MODEL_COLUMNS
from sentinelle.ai.model import MetaModel
from sentinelle.ai.trainer import train_walk_forward
from sentinelle.scalp import data as D

STEP = 14_400_000


def _cand(sign_of, n=1500, seed=11):
    """Gain lié à la première caractéristique, avec un signe qui dépend de la position dans le temps (0 → 1)."""
    rng = np.random.default_rng(seed)
    t = 1_600_000_000_000 + STEP * np.arange(n)
    X = pd.DataFrame(rng.normal(size=(n, len(MODEL_COLUMNS))), columns=MODEL_COLUMNS)
    sign = sign_of(np.arange(n) / (n - 1))
    r = np.where(sign * X[MODEL_COLUMNS[0]].to_numpy() + rng.normal(0, 0.7, n) > 0, 2.0, -1.0)
    return pd.concat([X, pd.DataFrame({"symbol": "A/USDC", "strategy": "trend_follow", "decision_ts": t, "exit_ts": t + STEP,
                                       "outcome": np.where(r > 0, "target", "stop"), "outcome_r": r})], axis=1)


def flip_in_calibration(x):
    return np.where((x >= 0.49) & (x < 0.63), -1.0, 1.0)


def wrong_everywhere_out_of_sample(x):
    return np.where(x < 0.19, 1.0, np.where(x < 0.48, -1.0, 1.0))


def test_the_guard_brings_a_non_positive_slope_back_to_the_base_rate_and_keeps_a_positive_one():
    rng = np.random.default_rng(0)
    p = rng.uniform(0.05, 0.95, 400)
    y_up = (rng.random(400) < p).astype(int)
    y_down = (rng.random(400) < 1 - p).astype(int)
    m = MetaModel("4h")
    fitted = m.fit_calibration(p, y_down, guard=True)
    rate = y_down.mean()
    assert fitted[0] < 0 and m.calib[0] == 0.0 and m.calibrate(np.array([0.1, 0.9])) == pytest.approx([rate, rate])
    fitted_plain = m.fit_calibration(p, y_down)
    assert m.calib == fitted_plain and fitted_plain[0] < 0  # sans garde-fou : comportement historique
    fitted_up = m.fit_calibration(p, y_up, guard=True)
    assert m.calib == fitted_up and fitted_up[0] > 0


def test_stable_calibration_pools_out_of_sample_periods_and_does_not_invert_a_good_model():
    cand = _cand(flip_in_calibration)
    platt = train_walk_forward(cand, "4h", recipe="prudent", with_importance=False)
    stable = train_walk_forward(cand, "4h", recipe="prudent", with_importance=False, calibration_mode="stable")
    assert platt.report["calibration_fit"]["inverted"] and platt.report["holdout"]["auc"] < 0.2
    cf = stable.report["calibration_fit"]
    folds = sum(f["test"] for f in stable.report["folds"])
    assert cf["mode"] == "stable" and cf["n"] == folds + platt.report["calibration_fit"]["n"] and cf["slope"] > 0
    assert not cf["inverted"] and not cf["flattened"]
    h = stable.report["holdout"]
    assert h["auc_raw"] == platt.report["holdout"]["auc_raw"]  # même modèle brut : seule la calibration change
    assert h["auc"] == pytest.approx(h["auc_raw"]) and h["auc"] > 0.85


def test_stable_calibration_never_inverts_and_says_so_when_the_model_was_wrong_out_of_sample():
    res = train_walk_forward(_cand(wrong_everywhere_out_of_sample), "4h", recipe="prudent", with_importance=False,
                             calibration_mode="stable")
    cf = res.report["calibration_fit"]
    assert cf["flattened"] and cf["slope"] == 0.0 and cf["slope_fitted"] < 0 and not cf["inverted"]
    assert res.report["holdout"]["auc"] == 0.5  # probabilités constantes : aucun classement, ni dans un sens ni dans l'autre
    assert any(r.startswith("Calibration stabilisée") for r in res.reasons)
    assert res.report["summary"]["calibration_mode"] == "stable" and res.report["summary"]["calibration_flattened"] is True


def test_the_default_is_still_the_historical_calibration_and_unknown_modes_are_refused():
    cand = _cand(flip_in_calibration, n=900)
    default = train_walk_forward(cand, "4h", recipe="prudent", with_importance=False)
    explicit = train_walk_forward(cand, "4h", recipe="prudent", with_importance=False, calibration_mode="platt")
    assert default.report["calibration_fit"] == explicit.report["calibration_fit"] and default.report["calibration_fit"]["mode"] == "platt"
    assert default.report["holdout"]["auc"] == explicit.report["holdout"]["auc"] and default.verdict == explicit.verdict
    with pytest.raises(ValueError):
        train_walk_forward(cand, "4h", calibration_mode="isotonique")


def _zip(rows, name="BTCUSDT-4h-2024-01.csv"):
    buf = io.StringIO()
    pd.DataFrame(rows).to_csv(buf, header=False, index=False)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, buf.getvalue())
    return out.getvalue()


def test_four_hour_archives_are_read_in_milliseconds(tmp_path):
    path = tmp_path / "a.zip"
    path.write_bytes(_zip([[1_704_067_200_000_000, 1, 2, 0.5, 1.5, 10, 0, 0, 0, 0, 0, 0],
                           [1_704_081_600_000, 1.5, 2, 1, 1.8, 11, 0, 0, 0, 0, 0, 0]]))
    d = S.read_bars(path)
    assert list(d.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert d["ts"].tolist() == [1_704_067_200_000, 1_704_081_600_000] and d["close"].tolist() == [1.5, 1.8]


def test_series_are_checksum_verified_skip_unlisted_months_and_never_touch_the_reserved_period(tmp_path):
    import hashlib

    body = _zip([[1_704_067_200_000 + 14_400_000 * k, 1, 2, 0.5, 1.5, 10, 0, 0, 0, 0, 0, 0] for k in range(3)])
    digest = hashlib.sha256(body).hexdigest()

    def handler(request):
        url = str(request.url)
        if "2023-12" in url:
            return httpx.Response(404)
        if url.endswith(".CHECKSUM"):
            return httpx.Response(200, text=f"{digest}  BTCUSDT-4h-2024-01.zip")
        return httpx.Response(200, content=body)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        df, info = S.load_series("BTC/USDT", "2023-12", "2024-01", tmp_path, client)
        assert info["mois_absents"] == ["2023-12"] and info["bougies_gardees"] == 3 and len(df) == 3
        with pytest.raises(D.ReservedPeriodError):
            S.load_series("BTC/USDT", "2026-08", "2026-09", tmp_path, client)


def test_each_origin_has_a_six_month_holdout_that_ends_at_the_origin():
    assert S.ORIGINS[0] == "2021-03-01" and S.ORIGINS[-1] == "2026-09-01" and len(S.ORIGINS) == 12
    decisions = np.arange(S._ms("2018-03-01"), S._ms("2021-03-01"), STEP)
    frac, start = S.holdout_fraction(decisions, S._ms("2021-03-01"))
    t0, t1 = decisions.min(), decisions.max()
    assert start == S._ms("2020-09-01") and int(t0 + (t1 - t0) * (1 - frac)) == pytest.approx(start, abs=1)


def _row(sum_r, n, brier, verdict="non validé", mean_r=None, base_mean_r=0.0, inverted=False, flattened=False, auc=0.55):
    return {"sum_r": sum_r, "n": n, "brier": brier, "verdict": verdict, "mode": "ia", "mean_r": mean_r, "base_mean_r": base_mean_r,
            "base_sum_r": 1.0, "base_n": 10, "inverted": inverted, "flattened": flattened, "auc": auc, "rate": 0.5}


def test_the_decision_rule_needs_all_four_criteria():
    origins = [{"platt": _row(s, 10, 0.25), "stable": _row(s * 0.5, 8, 0.24)} for s in (3.0, -4.0, 2.0)]
    bench = [{"rule": r, "platt": _row(0, 0, 0.2), "stable": _row(0, 0, 0.2)} for r in ("simple", "changement", "bruit")]
    good = S.judge(bench, origins)
    assert good["criteres"] == {"C1": True, "C2": True, "C3": True, "C4": True} and good["decision"] == "stabilisation démontrée"
    worse = [{"platt": o["platt"], "stable": {**o["stable"], "brier": 0.26}} for o in origins]
    assert S.judge(bench, worse)["criteres"]["C1"] is False and S.judge(bench, worse)["decision"] == "stabilisation non démontrée"


def test_an_origin_without_any_situation_in_its_control_window_counts_zero_for_both_variants():
    t = S._ms("2021-01-01") + STEP * np.arange(400)  # dernières décisions mi-avril 2021, origine en septembre 2022
    cand = pd.DataFrame({"decision_ts": t})
    out = S.origin_case(cand, S._ms("2022-09-01"))
    assert out["candidats_au_controle"] == 0 and out["part_controle"] <= 0
    for mode in S.MODES:
        assert out[mode]["n"] == 0 and out[mode]["sum_r"] == 0.0 and out[mode]["brier"] is None and out[mode]["holdout_start"] is None
