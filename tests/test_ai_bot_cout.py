"""Coût vu par le modèle : entraînement contre décision (aucun réseau)."""

import copy
import pickle

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import bot_cout as C
from sentinelle.ai import bot_reel as B
from sentinelle.config import DEFAULT_SETTINGS


class Echo:
    """Faux modèle : probabilité et espérance égales à cost_r ; refuse de voir les résultats des transactions."""
    threshold, metrics, version = 0.2, {"verdict": "validé"}, "v-test"

    def __init__(self):
        self.seen = []

    def predict(self, cand):
        assert not set(C.OUTCOME_COLUMNS) & set(cand.columns)
        self.seen.append(cand["cost_r"].to_numpy().copy())
        return cand["cost_r"].to_numpy(), cand["cost_r"].to_numpy()


def test_training_costs_and_defaults():
    s = B.bot_settings()
    assert C.costs(s) == (0.001, pytest.approx(0.0005), pytest.approx(0.0005))
    assert C.training_fee(s, C.VARIANTS["E0"][1]) == C.training_fee(s, C.VARIANTS["C2"][1]) == 0.001
    assert C.training_fee(s, C.VARIANTS["C1"][1]) == pytest.approx(0.0015)
    assert C.cost_scale(0.001, 0.0015, 0.0005) == pytest.approx(4 / 3)
    assert DEFAULT_SETTINGS["paper"]["fee_rate"] == 0.001 and DEFAULT_SETTINGS["portfolio"]["fx_cost_bps"] == 5.0  # défauts intacts


def test_corrected_decision_sees_training_cost_and_pays_the_fx_in_r():
    m = Echo()
    w = C.DecisionCorrigee(m, 0.001, 0.0015, 0.0005)
    cand = pd.DataFrame({"cost_r": [0.08, 0.20], "strategy": ["trend_follow", "trend_breakout"]})
    p, er = w.predict(cand)
    assert m.seen[0] == pytest.approx([0.06, 0.15])  # cost_r ramené au coût d'entraînement
    assert p == pytest.approx([0.06, 0.15])
    assert er == pytest.approx([0.06 - 0.02, 0.15 - 0.05])  # surcoût de change retranché en R
    assert cand["cost_r"].tolist() == [0.08, 0.20]  # la ligne de l'agent n'est pas modifiée
    assert (w.threshold, w.metrics, w.version) == (0.2, {"verdict": "validé"}, "v-test")
    assert copy.deepcopy(w).predict(cand)[1] == pytest.approx(er)
    assert isinstance(pickle.loads(pickle.dumps(C.DecisionCorrigee(None, 0.001, 0.0015, 0.0005))), C.DecisionCorrigee)


def test_wrap_leaves_exploration_alone():
    s = B.bot_settings()
    models = [{"origine": "a", "model": None, "start": 0, "end": 1, "verdict": "aucune situation au contrôle"},
              {"origine": "b", "model": Echo(), "start": 1, "end": 2, "verdict": "validé"}]
    out = C.wrap(models, s)
    assert out[0]["model"] is None and isinstance(out[1]["model"], C.DecisionCorrigee)
    assert out[1]["model"]._scale == pytest.approx(4 / 3) and models[1]["model"].__class__ is Echo


def test_diagnostic_counts_candidates_that_pass_only_through_the_skew():
    cand = pd.DataFrame({"decision_ts": [10, 11, 12, 13, 20], "cost_r": [0.18, 0.21, 0.30, 0.10, 0.5],
                         "strategy": ["trend_follow"] * 5, "outcome_r": [9.0] * 5, "outcome": [1.0] * 5, "exit_ts": [99] * 5})
    models = [{"origine": "a", "model": Echo(), "start": 10, "end": 14, "verdict": "validé"},
              {"origine": "b", "model": None, "start": 14, "end": 30, "verdict": "aucune situation au contrôle"}]
    d = C.diagnostic(cand, models, B.bot_settings())
    # au coût d'entraînement : 0.21 et 0.30 passent (seuil 0.2) ; à la décision (×4/3) : 0.18, 0.21, 0.30 ;
    # au coût complet (espérance d'entraînement − surcoût) : 0.30 seulement (0.21 − 0.07 < 0.2).
    assert d["totaux"] == {"acceptes_cout_entrainement": 2, "acceptes_decision": 3, "acceptes_cout_complet": 1,
                           "acceptes_grace_au_decalage": 2, "refuses_a_cause_du_decalage": 0}
    assert d["origines"][1] == {"origine": "b", "verdict": "aucune situation au contrôle", "n": 1}
    assert d["hausse_esperance"]["part_en_hausse"] == 1.0
    assert d["surcout_r"]["mediane"] == pytest.approx(np.median([0.06, 0.07, 0.10, 0.10 / 3]))


def _series(n, seed, base):
    rng = np.random.default_rng(seed)
    close = base * np.exp(np.cumsum(rng.normal(0.001, 0.02, n)))
    ts = np.arange(n, dtype=np.int64) * 14_400_000 + 1_577_836_800_000
    return pd.DataFrame({"ts": ts, "open": close * (1 - 0.002), "high": close * 1.01, "low": close * 0.99, "close": close,
                         "volume": rng.uniform(100, 200, n)})


def test_the_bot_replays_with_a_corrected_model():
    from sentinelle.ai import bot_ecart as E
    series = {"BTC/USDT": _series(1900, 1, 30_000.0), "ETH/USDT": _series(1900, 2, 2_000.0)}
    ts = series["BTC/USDT"]["ts"].to_numpy()
    echo = Echo()
    models = C.wrap([{"origine": "a", "model": echo, "start": int(ts[1600]), "end": int(ts[1850]), "verdict": "validé"}],
                    B.bot_settings())
    periods = E.run_variant(series, models, {"initial": 1000.0})
    assert [p["mode"] for p in periods] == ["modèle validé"] and periods[0]["initial"] == 1000.0
    assert echo.seen, "l'agent doit interroger le modèle enveloppé"
