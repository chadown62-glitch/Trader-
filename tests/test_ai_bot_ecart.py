"""Écart modèle étudié / bot fictif : chaque contrainte levée seule (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import bot_ecart as E
from sentinelle.ai import bot_reel as B
from sentinelle.config import DEFAULT_SETTINGS

H4 = 14_400_000


def test_each_variant_changes_only_its_own_lever():
    base = B.bot_settings()
    assert E.variant_settings({}) == base
    s1 = E.variant_settings(E.VARIANTS["E1"][1])
    assert B.enabled(s1) == list(DEFAULT_SETTINGS["ai"]["strategies"]) and s1["risk"] == base["risk"]
    s3 = E.variant_settings(E.VARIANTS["E3"][1])
    assert s3["ai"]["regime_filter"] is False and B.enabled(s3) == B.enabled(base)
    s5 = E.variant_settings(E.VARIANTS["E5"][1])
    assert s5["paper"]["fee_rate"] == 0 and s5["paper"]["slippage_bps"] == 0 and s5["portfolio"]["fx_cost_bps"] == 0
    assert s5["ai"] == base["ai"] and s5["risk"] == base["risk"]
    for code in ("E0", "E2", "E4"):
        assert E.variant_settings(E.VARIANTS[code][1]) == base  # taille et capital passent par l'exécution
    s6 = E.variant_settings(E.VARIANTS["E6"][1])
    assert s6["ai"]["regime_filter"] is False and len(B.enabled(s6)) == 5 and s6["paper"] == base["paper"]
    assert DEFAULT_SETTINGS["ai"]["regime_filter"] is True and DEFAULT_SETTINGS["paper"]["fee_rate"] == 0.001  # défauts intacts


def test_models_are_shared_by_strategy_set_and_trained_with_default_costs():
    keys = {code: E.model_key(levers) for code, (_, levers) in E.VARIANTS.items()}
    assert keys["E0"] == keys["E2"] == keys["E3"] == keys["E4"] == keys["E5"] == ("trend_breakout", "trend_follow")
    assert keys["E1"] == keys["E6"] and len(keys["E1"]) == 5
    assert len(set(keys.values())) == 2


def test_full_size_only_applies_to_a_model():
    s = B.bot_settings()
    assert E.period_mode(s, object(), "non validé", True) == (s, "modèle à pleine taille")
    assert E.period_mode(s, None, "aucune situation au contrôle", True) == (s, "exploration")
    cfg, mode = E.period_mode(s, object(), "non validé", False)
    assert mode == "modèle à l'essai" and cfg["risk"]["risk_per_trade"] == pytest.approx(0.0025)


def _series(n, seed, base):
    rng = np.random.default_rng(seed)
    close = base * np.exp(np.cumsum(rng.normal(0.0004, 0.02, n)))
    ts = np.arange(n, dtype=np.int64) * H4 + 1_577_836_800_000
    return pd.DataFrame({"ts": ts, "open": close * (1 - 0.002), "high": close * 1.01, "low": close * 0.99, "close": close,
                         "volume": rng.uniform(100, 200, n)})


def test_a_variant_chains_its_periods_from_its_own_capital():
    series = {"BTC/USDT": _series(1900, 1, 30_000.0), "ETH/USDT": _series(1900, 2, 2_000.0)}
    ts = series["BTC/USDT"]["ts"].to_numpy()
    models = [{"origine": "a", "model": None, "start": int(ts[1650]), "end": int(ts[1750]), "verdict": "aucun"},
              {"origine": "b", "model": None, "start": int(ts[1750]), "end": int(ts[1850]), "verdict": "aucun"}]
    periods = E.run_variant(series, models, {"initial": 1000.0})
    assert [p["mode"] for p in periods] == ["exploration", "exploration"]
    assert periods[0]["initial"] == 1000.0 and periods[1]["initial"] == pytest.approx(periods[0]["final_equity"])
    res = E.summarize(periods, {"initial": 1000.0}, 0.10)
    assert res["chemins"]["reprise_semestrielle"]["capital_final"] == pytest.approx(periods[1]["final_equity"])
    assert res["totaux"]["frais_en_part_du_capital_initial"] == pytest.approx(res["totaux"]["frais"] / 1000.0)


def test_gaps_are_measured_against_the_default_bot():
    def res(annual, dd, entries, r):
        return {"chemins": {"reprise_semestrielle": {"rendement_annuel": annual, "drawdown_max": dd, "calmar": annual / dd}},
                "totaux": {"entrees": entries, "somme_r": r}}
    gaps = E.compare({"E0": res(0.03, 0.17, 355, 27.9), "E5": res(0.08, 0.12, 400, 40.0)})
    assert gaps["E0"] == {"rendement_annuel": 0.0, "drawdown_max": 0.0, "calmar": 0.0, "entrees": 0, "somme_r": 0.0}
    assert gaps["E5"]["rendement_annuel"] == pytest.approx(0.05) and gaps["E5"]["entrees"] == 45
    assert gaps["E5"]["calmar"] == pytest.approx(0.08 / 0.12 - 0.03 / 0.17)
