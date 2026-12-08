"""Plusieurs bots équilibrés en risque contre un bot unique (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import multibots as M
from sentinelle.ai.labeling import MODEL_COLUMNS

STEP = 14_400_000
WEEK = 7 * 86_400_000


def _t(rows):
    return pd.DataFrame(rows, columns=["symbol", "strategy", "decision_ts", "exit_ts", "er", "outcome_r", "risk_frac"])


def test_the_current_single_bot_stakes_a_third_and_never_overcommits():
    trades = _t([("A", "x", 0, 2, 0.5, 2.0, 0.05), ("B", "y", 0, 2, 0.4, -1.0, 0.05), ("C", "z", 0, 2, 0.3, 1.0, 0.10),
                 ("D", "w", 0, 2, 0.2, 5.0, 0.10), ("E", "x", 3, 4, 0.1, -1.0, 0.10)])
    out = M.simulate(trades, 0, 2 * WEEK, "tiers", 3, False)
    assert out["transactions"] == 4  # la quatrième position simultanée est refusée
    assert out["multiple_final"] == pytest.approx(1 + 1 / 3 * (0.1 - 0.05 + 0.1) - 0.35 * 0.1)
    assert out["drawdown_max"] == pytest.approx(0.035 / 1.05)
    assert out["rendement_hebdomadaire"] == pytest.approx(out["multiple_final"] ** 0.5 - 1)
    assert out["calmar"] == pytest.approx(out["rendement_annuel"] / out["drawdown_max"])


def test_risk_balanced_stakes_risk_one_percent_and_are_capped_by_free_capital():
    trades = _t([("A", "x", 0, 2, 0.5, 1.0, 0.05), ("B", "y", 0, 2, 0.4, 1.0, 0.02), ("C", "z", 0, 2, 0.3, 1.0, 0.01)])
    out = M.simulate(trades, 0, WEEK, "risque", 3, False)
    assert out["transactions"] == 3 and out["mise_mediane"] == pytest.approx(0.3)  # mises 0,2 ; 0,5 ; puis 0,3 (reste libre)
    assert out["multiple_final"] == pytest.approx(1 + 0.2 * 0.05 + 0.5 * 0.02 + 0.3 * 0.01)
    assert out["capital_minimal_plancher"] == pytest.approx(10 / 0.3)
    with pytest.raises(ValueError):
        M.simulate(trades, 0, WEEK, "kelly", 3, False)


def test_five_bots_hold_at_most_one_position_per_strategy():
    trades = _t([("A", "x", 0, 2, 0.5, 1.0, 0.05), ("B", "x", 0, 2, 0.4, 1.0, 0.05), ("C", "y", 0, 2, 0.3, 1.0, 0.05),
                 ("D", "x", 3, 4, 0.2, 1.0, 0.05)])
    pooled = M.simulate(trades, 0, WEEK, "risque", 5, False)
    split = M.simulate(trades, 0, WEEK, "risque", 5, True)
    assert pooled["transactions"] == 4 and split["transactions"] == 3  # B refusée : le bot « x » a déjà une position


def test_the_reference_ratios_follow_the_objective_and_the_video():
    assert M.OBJECTIVE_CALMAR == pytest.approx(((1.015 ** (365.25 / 7)) - 1) / 0.10)
    assert 11 < M.OBJECTIVE_CALMAR < 12.5 and M.PRO_CALMAR == pytest.approx((1.0, 1.5))


def test_the_decision_needs_a_25_percent_better_ratio_and_a_positive_return():
    base = {"calmar": 0.2, "rendement_annuel": 0.1}
    assert M.judge({"A0": base, "A2": {"calmar": 0.26, "rendement_annuel": 0.05}})["decision"] == "plusieurs bots favorables"
    assert M.judge({"A0": base, "A2": {"calmar": 0.24, "rendement_annuel": 0.05}})["criteres"]["M1"] is False
    assert M.judge({"A0": base, "A2": {"calmar": 0.5, "rendement_annuel": -0.01}})["decision"] == "avantage de plusieurs bots non démontré"
    assert M.judge({"A0": {"calmar": None, "rendement_annuel": 0.0}, "A2": base})["criteres"]["M1"] is False


def test_the_replicated_trades_carry_their_strategy_and_match_the_trainer():
    rng = np.random.default_rng(5)
    n = 3000
    t = 1_600_000_000_000 + STEP * np.arange(n)
    X = pd.DataFrame(rng.normal(size=(n, len(MODEL_COLUMNS))), columns=MODEL_COLUMNS)
    r = np.where(X[MODEL_COLUMNS[0]].to_numpy() + rng.normal(0, 0.8, n) > 0, 2.0, -1.0)
    strat = np.where(np.arange(n) % 3 == 0, "mean_reversion", "trend_follow")
    cand = pd.concat([X, pd.DataFrame({"symbol": "A/USDC", "strategy": strat, "decision_ts": t, "exit_ts": t + STEP,
                                       "entry_ref": 100.0, "stop": 95.0, "outcome": np.where(r > 0, "target", "stop"),
                                       "outcome_r": r})], axis=1)
    out = M.origin_trades(cand, int(t.max()) + STEP)
    assert out["n_rapport"] == len(out["ai"]) > 0 and set(out["ai"]["strategy"]) <= {"mean_reversion", "trend_follow"}
    assert np.allclose(out["ai"]["risk_frac"], 0.05)
    assert set(M.by_strategy(out["ai"])) == set(out["ai"]["strategy"])
