"""Abstention par régime de marché sur les transactions de l'IA (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import regimes_ia as R
from sentinelle.scalp import regimes as RG

DAY = 86_400_000
STEP = 14_400_000


def _ms(day: str) -> int:
    return int(pd.Timestamp(day, tz="UTC").value // 1_000_000)


def _t(rows):
    return pd.DataFrame(rows, columns=["symbol", "strategy", "decision_ts", "exit_ts", "er", "outcome_r", "risk_frac"])


def test_the_daily_close_is_the_last_four_hour_close_of_each_utc_day():
    ts = np.arange(_ms("2021-01-01"), _ms("2021-01-04"), STEP)
    btc = pd.DataFrame({"ts": ts, "close": np.arange(len(ts), dtype=float)})
    eth = pd.DataFrame({"ts": ts[6:], "close": 100 + np.arange(len(ts) - 6, dtype=float)})  # pas de bougie le 1er janvier
    c = R.daily_close({"BTC/USDT": btc, "ETH/USDT": eth})
    assert list(c.columns) == ["BTCUSDT", "ETHUSDT"] and len(c) == 3
    assert c["BTCUSDT"].tolist() == [5.0, 11.0, 17.0]
    assert np.isnan(c["ETHUSDT"].iloc[0]) and c["ETHUSDT"].iloc[1] == 105.0


def test_a_decision_uses_the_regime_of_the_previous_day_only():
    mask = pd.Series([False, True, False], index=pd.date_range("2021-01-01", periods=3, freq="D"))
    trades = _t([("A", "x", _ms("2021-01-02"), 0, 0.1, 1.0, 0.05),            # minuit le 2 : veille = 1er, libre
                 ("A", "x", _ms("2021-01-02") + 3 * STEP, 0, 0.1, 1.0, 0.05),  # le 2 à midi : veille = 1er, libre
                 ("A", "x", _ms("2021-01-03"), 0, 0.1, 1.0, 0.05),             # le 3 : veille = 2, en abstention
                 ("A", "x", _ms("2021-01-03") + 5 * STEP, 0, 0.1, 1.0, 0.05),  # le 3 en fin de journée : bloquée aussi
                 ("A", "x", _ms("2021-01-09"), 0, 0.1, 1.0, 0.05)])            # régime inconnu : pas d'abstention
    assert R.blocked(trades, mask).tolist() == [False, False, True, True, False]


def test_the_masks_are_the_four_registered_rules_without_missing_values():
    days = pd.date_range("2019-01-01", periods=500, freq="D")
    rng = np.random.default_rng(0)
    close = pd.DataFrame({"BTCUSDT": 100 * np.exp(np.cumsum(rng.normal(0, 0.03, len(days)))),
                          "ETHUSDT": 10 * np.exp(np.cumsum(rng.normal(0, 0.04, len(days))))}, index=days)
    masks = R.daily_masks(close)
    assert list(masks) == list(RG.rules(RG.regimes(close, close.notna())))
    for m in masks.values():
        assert m.dtype == bool and m.index.equals(days)
    assert not masks["A1 BTC en range"].iloc[:30].any()  # efficacité inconnue au début : pas d'abstention
    assert RG.ER_WINDOW == 30 and RG.ER_TREND == 0.3 and RG.VOL_WINDOW == 20 and RG.SHIFT_DAYS == 365  # règles inchangées


def test_each_rule_is_paired_with_its_control_shifted_by_one_year():
    days = pd.date_range("2020-01-01", periods=800, freq="D")
    mask = pd.Series(days < pd.Timestamp("2020-02-01"), index=days)
    trades = _t([("A", "x", _ms("2020-01-10"), _ms("2020-01-11"), 0.1, -1.0, 0.05),
                 ("A", "x", _ms("2021-01-15"), _ms("2021-01-16"), 0.1, 2.0, 0.05)])
    out = R.portfolios(trades, {"A1 BTC en range": mask}, _ms("2020-01-01"), _ms("2022-01-01"), R.SIZING)
    assert out["R0"]["transactions"] == 2
    assert out["A1 BTC en range"]["transactions"] == 1 and out["A1 BTC en range"]["r_retire"] == pytest.approx(-1.0)
    assert out["témoin A1 BTC en range"]["transactions"] == 1 and out["témoin A1 BTC en range"]["r_retire"] == pytest.approx(2.0)
    assert out["A1 BTC en range"]["part_retiree"] == pytest.approx(0.5)


def test_the_windows_only_keep_decisions_taken_inside():
    days = pd.date_range("2020-01-01", periods=2500, freq="D")
    mask = pd.Series(False, index=days)
    trades = _t([("A", "x", _ms("2021-01-10"), _ms("2021-01-11"), 0.1, 1.0, 0.05),
                 ("A", "x", _ms("2023-01-10"), _ms("2023-01-11"), 0.1, 1.0, 0.05),
                 ("A", "x", _ms("2023-02-10"), _ms("2023-02-11"), 0.1, -1.0, 0.05)])
    rows = R.by_window(trades, {"A1 BTC en range": mask}, R.SIZING)
    assert [w["fenetre"] for w in rows] == [list(w) for w in R.WINDOWS]
    assert [w["R0"]["transactions"] for w in rows] == [1, 2, 0]


def test_a_rule_is_favourable_only_if_the_four_criteria_hold():
    def p(calmar, dd=0.2, annual=0.05):
        return {"calmar": calmar, "drawdown_max": dd, "rendement_annuel": annual}
    whole = {"R0": p(0.28, 0.29), "A1 BTC en range": p(0.40), "témoin A1 BTC en range": p(0.30),
             "A2 BTC en tendance baissière": p(0.40), "témoin A2 BTC en tendance baissière": p(0.45)}
    windows = [{"R0": p(0, 0.2), "A1 BTC en range": p(0, 0.1), "A2 BTC en tendance baissière": p(0, 0.1)},
               {"R0": p(0, 0.2), "A1 BTC en range": p(0, 0.2), "A2 BTC en tendance baissière": p(0, 0.3)},
               {"R0": p(0, 0.2), "A1 BTC en range": p(0, 0.3), "A2 BTC en tendance baissière": p(0, 0.3)}]
    out = R.judge(whole, windows, ["A1 BTC en range", "A2 BTC en tendance baissière"])
    assert out["criteres"]["A1 BTC en range"] == {"N1": True, "N2": True, "N3": True, "N4": True}
    assert out["criteres"]["A2 BTC en tendance baissière"] == {"N1": True, "N2": False, "N3": False, "N4": True}
    assert out["decision"] == "abstention par régime favorable : A1 BTC en range"
    whole["A1 BTC en range"] = p(0.34)  # 0,34 < 1,25 × 0,28 = 0,35
    assert R.judge(whole, windows, ["A1 BTC en range"])["decision"] == "abstention par régime non démontrée"
    whole["A1 BTC en range"] = p(0.50, annual=-0.01)
    assert R.judge(whole, windows, ["A1 BTC en range"])["criteres"]["A1 BTC en range"]["N4"] is False
