"""Admission crypto par crypto et portefeuille de 30 € en euros (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import admission as A
from sentinelle.ai.labeling import MODEL_COLUMNS

STEP = 14_400_000
DAY = 86_400_000


def _trades(rows):
    return pd.DataFrame(rows, columns=["symbol", "decision_ts", "exit_ts", "er", "outcome_r", "risk_frac"])


def test_a_crypto_is_admitted_unless_the_ai_lost_on_it_in_earlier_control_periods():
    first = _trades([("A", 0, 1, 0.1, 2.0, 0.02), ("B", 0, 1, 0.1, -1.0, 0.02), ("C", 0, 1, 0.1, 1.0, 0.02)])
    second = _trades([("C", 2, 3, 0.1, -1.0, 0.02)])
    assert A.admitted([], {"A", "B", "C", "D"}) == {"A", "B", "C", "D"}  # aucun historique : toutes admises
    assert A.admitted([first], {"A", "B", "C", "D"}) == {"A", "C", "D"}
    assert A.admitted([first, second], {"A", "B", "C", "D"}) == {"A", "C", "D"}  # C : +1 − 1 = 0, admise


def test_the_admission_only_uses_earlier_periods_and_keeps_counting_excluded_cryptos():
    pool = _trades([("A", 0, 1, 0.0, 0.0, 0.02), ("B", 0, 1, 0.0, 0.0, 0.02)])
    periods = [
        {"ai": _trades([("A", 0, 1, 0.1, 1.0, 0.02), ("B", 0, 1, 0.1, -1.0, 0.02)]), "pool": pool},
        {"ai": _trades([("A", 10, 11, 0.1, 1.0, 0.02), ("B", 10, 11, 0.1, 3.0, 0.02)]), "pool": pool},  # B exclue (−1 avant)
        {"ai": _trades([("A", 20, 21, 0.1, 1.0, 0.02), ("B", 20, 21, 0.1, 1.0, 0.02)]), "pool": pool},  # B réadmise (−1 + 3 ≥ 0)
    ]
    res = A.arm(periods, {"A", "B"}, admission=True)
    assert res["r_par_periode"] == [0.0, 1.0, 2.0] and res["transactions"] == 5
    assert res["cryptos_admises_par_periode"] == [2, 1, 2]
    plain = A.arm(periods, {"A", "B"}, admission=False)
    assert plain["r_par_periode"] == [0.0, 4.0, 2.0] and plain["transactions"] == 6
    only_a = A.arm(periods, {"A"}, admission=False)
    assert only_a["r_par_periode"] == [1.0, 1.0, 1.0] and only_a["r_par_crypto"] == {"A": 3.0}


def test_the_30_euro_portfolio_stakes_a_third_with_a_10_euro_floor_and_never_overcommits():
    week = 7 * DAY
    trades = _trades([
        ("A", 0, 2, 0.5, 2.0, 0.05),   # 10 € × 2 R × 5 % = +1,00 €
        ("B", 0, 2, 0.4, -1.0, 0.05),  # −0,50 €
        ("C", 0, 2, 0.3, 1.0, 0.10),   # +1,00 €
        ("D", 0, 2, 0.2, 5.0, 0.10),   # quatrième position simultanée : refusée
        ("E", 3, 4, 0.1, -1.0, 0.10),  # capital 31,50 € → mise 10,50 € → −1,05 €
    ])
    out = A.euro_portfolio(trades, 0, 2 * week)
    assert out["transactions"] == 4 and out["capital_final"] == pytest.approx(30.45)
    assert out["drawdown_max"] == pytest.approx(1.05 / 31.5)  # les trois sorties simultanées comptent ensemble (+1,50 €)
    assert out["rendement_hebdomadaire"] == pytest.approx(1.015 ** 0.5 - 1)  # +1,5 % en deux semaines
    assert out["objectif_atteint"] is False
    assert A.euro_portfolio(trades, 0, week // 2)["objectif_atteint"] is True  # +1,5 % en une demi-semaine, drawdown 3,3 %
    after_loss = A.euro_portfolio(_trades([("A", 0, 1, 0.1, -1.0, 0.9), ("B", 2, 3, 0.1, 5.0, 0.5)]), 0, week)
    assert after_loss["capital_final"] == pytest.approx(46.0) and after_loss["transactions"] == 2  # 21 € : mise plancher de 10 €
    broke = A.euro_portfolio(_trades([("A", 0, 1, 0.1, -1.0, 1.0), ("B", 0, 1, 0.1, -1.0, 1.0), ("C", 0, 1, 0.1, -1.0, 0.25),
                                      ("D", 2, 3, 0.1, 5.0, 0.5)]), 0, week)
    assert broke["capital_final"] == pytest.approx(7.5) and broke["transactions"] == 3  # sous 10 € : plus aucune position


def test_the_capped_portfolio_keeps_the_best_expectations():
    t = 1_700_000_000_000
    trades = _trades([("A", t, t + 2 * STEP, 0.1, 1.0, 0.02), ("B", t, t + 2 * STEP, 0.5, 2.0, 0.02), ("C", t, t + 2 * STEP, 0.3, 3.0, 0.02),
                      ("D", t, t + 2 * STEP, 0.4, 4.0, 0.02), ("E", t + 3 * STEP, t + 4 * STEP, 0.0, 6.0, 0.02)])
    assert sorted(A.capped_frame(trades)["outcome_r"].tolist()) == [2.0, 3.0, 4.0, 6.0]


def _cand(n=3000, seed=5):
    rng = np.random.default_rng(seed)
    t = 1_600_000_000_000 + STEP * np.arange(n)
    X = pd.DataFrame(rng.normal(size=(n, len(MODEL_COLUMNS))), columns=MODEL_COLUMNS)
    r = np.where(X[MODEL_COLUMNS[0]].to_numpy() + rng.normal(0, 0.8, n) > 0, 2.0, -1.0)
    sym = np.where(np.arange(n) % 2 == 0, "A/USDC", "B/USDC")
    return pd.concat([X, pd.DataFrame({"symbol": sym, "strategy": "trend_follow", "decision_ts": t, "exit_ts": t + STEP,
                                       "entry_ref": 100.0, "stop": 97.0, "outcome": np.where(r > 0, "target", "stop"),
                                       "outcome_r": r})], axis=1)


def test_the_replicated_trades_match_the_trainer_and_carry_symbol_and_stop_distance():
    cand = _cand()
    out = A.origin_frames(cand, int(cand["decision_ts"].max()) + STEP)
    assert out["n_rapport"] == len(out["ai"]) > 0 and set(out["ai"]["symbol"]) <= {"A/USDC", "B/USDC"}
    assert np.allclose(out["ai"]["risk_frac"], 0.03) and len(out["pool"]) >= len(out["ai"])
    late = A.origin_frames(cand, int(cand["decision_ts"].min()) + 1200 * DAY)
    assert late["verdict"] == "aucune situation au contrôle" and late["ai"].empty


def _arm(p, reg, per_trade, capped_sum):
    return {"probabilite_hasard": p, "regularite": reg, "r_par_transaction": per_trade, "portefeuille_30": {"somme_r": capped_sum}}


def test_the_decision_rule_compares_the_admission_arm_with_the_current_eight():
    arms = {"8|actuel": _arm(0.146, 0.45, 0.121, 67.6), "15|admission": _arm(0.05, 0.5, 0.11, 70.0)}
    assert A.judge(arms)["decision"] == "admission favorable"
    worse = {**arms, "15|admission": _arm(0.05, 0.5, 0.10, 70.0)}
    assert A.judge(worse)["criteres"]["D3"] is False and A.judge(worse)["decision"] == "admission non démontrée"
    assert A.judge({**arms, "15|admission": _arm(None, None, None, 0.0)})["decision"] == "admission non démontrée"
