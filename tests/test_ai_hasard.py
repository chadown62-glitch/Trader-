"""Ensachage du modèle (option, défaut inchangé) et outillage de la mesure « part de hasard » (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import hasard as H
from sentinelle.ai.labeling import MODEL_COLUMNS
from sentinelle.ai.model import RECIPES, MetaModel
from sentinelle.ai.trainer import train_walk_forward

STEP = 14_400_000


def _cand(n=3000, seed=5):
    """Gain lié à la première caractéristique (signal stable), une décision toutes les 4 h."""
    rng = np.random.default_rng(seed)
    t = 1_600_000_000_000 + STEP * np.arange(n)
    X = pd.DataFrame(rng.normal(size=(n, len(MODEL_COLUMNS))), columns=MODEL_COLUMNS)
    r = np.where(X[MODEL_COLUMNS[0]].to_numpy() + rng.normal(0, 0.8, n) > 0, 2.0, -1.0)
    return pd.concat([X, pd.DataFrame({"symbol": "A/USDC", "strategy": "trend_follow", "decision_ts": t, "exit_ts": t + STEP,
                                       "outcome": np.where(r > 0, "target", "stop"), "outcome_r": r})], axis=1)


def test_bagging_is_off_by_default_and_deterministic_when_on():
    cand = _cand(1200)
    plain = MetaModel("4h").fit(cand)
    assert plain.bags == 0 and len(plain.members) == len(RECIPES[plain.chosen])
    a, b = MetaModel("4h", bags=4).fit(cand), MetaModel("4h", bags=4).fit(cand)
    assert len(a.members) == 4 * len(RECIPES[a.chosen])
    X = cand[MODEL_COLUMNS].iloc[:200]
    assert np.array_equal(a.raw_proba(X), b.raw_proba(X))  # tirages fixés : même modèle à chaque entraînement
    assert not np.allclose(a.raw_proba(X), plain.raw_proba(X))


def test_models_saved_before_bagging_load_as_unbagged():
    old = MetaModel("4h").__dict__.copy()
    del old["bags"]
    m = MetaModel.__new__(MetaModel)
    m.__setstate__(old)
    assert m.bags == 0


def test_the_trainer_default_is_unchanged_and_records_the_number_of_bags():
    cand = _cand(1500)
    default = train_walk_forward(cand, "4h", recipe="prudent", with_importance=False)
    explicit = train_walk_forward(cand, "4h", recipe="prudent", with_importance=False, bags=0)
    assert default.report["holdout"] == explicit.report["holdout"] and default.report["bags"] == 0
    bagged = train_walk_forward(cand, "4h", recipe="prudent", with_importance=False, bags=3)
    assert bagged.report["bags"] == 3 and len(bagged.eval_model.members) == 3


def test_the_chance_probability_is_small_for_the_best_picks_and_large_for_the_worst():
    pool = np.linspace(-1, 2, 300)
    best = [{"pool": pool.tolist(), "ai": np.sort(pool)[-30:].tolist()}]
    worst = [{"pool": pool.tolist(), "ai": np.sort(pool)[:30].tolist()}]
    assert H.chance_probability(best, draws=2000) == pytest.approx(1 / 2001)
    assert H.chance_probability(worst, draws=2000) == 1.0
    assert H.chance_probability([{"pool": [1.0], "ai": []}]) is None
    middle = [{"pool": pool.tolist(), "ai": pool[::10].tolist()}]  # tirage régulier : ni bon ni mauvais
    assert 0.2 < H.chance_probability(middle, draws=2000) < 0.8
    assert H.chance_probability(middle, draws=500) == H.chance_probability(middle, draws=500)  # graine fixée


def test_the_30_euro_portfolio_holds_at_most_three_positions_and_prefers_the_best_expectation():
    t = 1_700_000_000_000
    trades = pd.DataFrame({"decision_ts": [t] * 5 + [t + 3 * STEP], "exit_ts": [t + 2 * STEP] * 5 + [t + 4 * STEP],
                           "er": [0.1, 0.5, 0.3, 0.4, 0.2, 0.0], "outcome_r": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]})
    assert sorted(H.capped(trades).tolist()) == [2.0, 3.0, 4.0, 6.0]  # les 3 meilleures espérances, puis la place libérée


def test_the_part_before_a_change_of_unit_is_dropped():
    df = pd.DataFrame({"ts": np.arange(6), "close": [1.0, 1.1, 1.05, 1100.0, 1120.0, 1110.0]})
    kept = H.after_redenomination(df)
    assert kept["ts"].tolist() == [3, 4, 5]
    calm = pd.DataFrame({"ts": np.arange(3), "close": [1.0, 3.0, 1.0]})  # ×3 puis ÷3 : un mouvement de prix, gardé
    assert len(H.after_redenomination(calm)) == 3


def test_the_replicated_ai_trades_match_the_trainer_report():
    cand = _cand(3000)
    end = int(cand["decision_ts"].max()) + STEP
    out = H.origin_trades(cand, end, bags=0)
    assert out["n_rapport"] == len(out["ai"]) > 0 and len(out["pool"]) >= len(out["ai"])
    assert len(out["ai_capped"]) <= len(out["ai"])
    empty = H.origin_trades(cand, int(cand["decision_ts"].min()) + 400 * 86_400_000 * 3, bags=0)  # bien après les données
    assert empty["verdict"] == "aucune situation au contrôle" and empty["ai"] == []


def _arm(p, reg, per_trade, capped_sum):
    return {"probabilite_hasard": p, "regularite": reg, "r_par_transaction": per_trade, "portefeuille_30": {"somme_r": capped_sum}}


def test_the_decision_rules_need_every_criterion():
    arms = {"8|actuel": _arm(0.30, 0.5, 0.10, 20.0), "8|ensache": _arm(0.10, 0.6, 0.09, 25.0),
            "15|actuel": _arm(0.05, 0.7, 0.11, 30.0), "15|ensache": _arm(0.04, 0.8, 0.12, 35.0)}
    good = H.judge(arms)
    assert all(good["A"].values()) and good["decision_A"] == "aléatoire réduit"
    assert all(good["B"].values()) and good["decision_B"] == "élargissement favorable"
    worse = {**arms, "8|ensache": _arm(0.10, 0.6, 0.07, 25.0), "15|actuel": _arm(0.05, 0.7, 0.11, 19.0)}
    bad = H.judge(worse)
    assert bad["A"]["A3"] is False and bad["decision_A"] == "réduction de l'aléatoire non démontrée"
    assert bad["B"]["B4"] is False and bad["decision_B"] == "élargissement non démontré"
    assert H.judge({**arms, "8|ensache": _arm(None, None, None, 0.0)})["decision_A"] == "réduction de l'aléatoire non démontrée"


def test_the_wider_universe_adds_seven_assets_and_stops_before_the_reserved_period():
    assert len(H.UNIVERSES["8"]) == 8 and len(H.UNIVERSES["15"]) == 15
    assert set(H.UNIVERSES["8"]) < set(H.UNIVERSES["15"])
    assert H.LAST_MONTH < "2026-09" and all(first < H.LAST_MONTH for first in H.UNIVERSES["15"].values())
