"""Le bot fictif tel qu'il est réglé, rejoué par périodes (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import bot_reel as B
from sentinelle.config import DEFAULT_SETTINGS

H4 = 14_400_000


def _p(start, initial, curve, halted=False):
    eq = [[start + (i + 1) * H4, v] for i, v in enumerate(curve)]
    return {"start": start, "end": start + len(curve) * H4, "initial": initial, "final_equity": curve[-1], "halted": halted, "equity": eq}


def test_the_bot_keeps_its_default_settings_except_the_usdt_pairs():
    s = B.bot_settings()
    assert s["general"]["quote"] == "USDT" and all(x.endswith("/USDT") for x in s["general"]["watchlist"])
    assert sorted(B.enabled(s)) == ["trend_breakout", "trend_follow"]
    assert s["risk"] == DEFAULT_SETTINGS["risk"] and s["ai"] == DEFAULT_SETTINGS["ai"] and s["paper"] == DEFAULT_SETTINGS["paper"]
    assert s["risk"]["max_drawdown"] == 0.10 and s["ai"]["regime_filter"] is True
    assert DEFAULT_SETTINGS["general"]["quote"] == "USDC"  # les défauts ne sont pas modifiés


def test_resuming_every_period_chains_capital_and_measures_the_whole_drawdown():
    p1 = _p(0, 30.0, [31.0, 33.0, 29.6, 30.0], halted=True)  # 10,3 % sous 33 : arrêt de sécurité
    p2 = _p(4 * H4, 30.0, [32.0, 36.0])
    out = B.chain([p1, p2])
    r = out["reprise_semestrielle"]
    assert r["capital_final"] == 36.0 and r["periodes_arretees"] == 1
    assert r["drawdown_max"] == pytest.approx(1 - 29.6 / 33.0)
    assert r["calmar"] == pytest.approx(r["rendement_annuel"] / r["drawdown_max"])
    n = out["sans_reprise"]
    assert n["capital_final"] == 30.0 and n["premier_arret"]["periode"] == 0
    assert n["premier_arret"]["vers"] == 3 * H4  # première baisse de 10 % depuis le plus haut
    weeks = 6 * H4 / (7 * 86_400_000)
    assert n["rendement_hebdomadaire"] == pytest.approx(1.0 ** (1 / weeks) - 1)


def test_without_any_halt_both_readings_agree():
    out = B.chain([_p(0, 30.0, [30.5, 31.0]), _p(2 * H4, 31.0, [30.8, 32.0])])
    assert out["sans_reprise"]["premier_arret"] is None
    assert out["sans_reprise"]["capital_final"] == out["reprise_semestrielle"]["capital_final"] == 32.0
    assert out["sans_reprise"]["drawdown_max"] == pytest.approx(out["reprise_semestrielle"]["drawdown_max"])
    assert B.chain([]) == {}


def _series(n, seed, base):
    rng = np.random.default_rng(seed)
    close = base * np.exp(np.cumsum(rng.normal(0.0004, 0.02, n)))
    ts = np.arange(n, dtype=np.int64) * H4 + 1_577_836_800_000  # 1er janvier 2020
    return pd.DataFrame({"ts": ts, "open": close * (1 - 0.002), "high": close * 1.01, "low": close * 0.99, "close": close,
                         "volume": rng.uniform(100, 200, n)})


def test_a_period_replays_the_real_bot_without_reading_beyond_its_end():
    series = {"BTC/USDT": _series(1900, 1, 30_000.0), "ETH/USDT": _series(1900, 2, 2_000.0)}
    ts = series["BTC/USDT"]["ts"].to_numpy()
    start, end = int(ts[1700]), int(ts[1800])
    r = B.run_period(series, None, start, end, B.bot_settings(), 30.0)
    assert r["initial"] == 30.0 and r["start"] == start and r["end"] <= end
    assert all(e[0] <= end for e in r["equity"]) and r["final_equity"] > 0
    assert set(B.PERIOD_FIELDS) <= set(r)


def test_the_period_mode_follows_the_paper_bot():
    s = B.bot_settings()
    assert B.period_mode(s, None, "données insuffisantes") == (s, "exploration")
    assert B.period_mode(s, object(), "validé") == (s, "modèle validé")
    cfg, mode = B.period_mode(s, object(), "non validé")
    assert mode == "modèle à l'essai" and cfg["risk"]["risk_per_trade"] == pytest.approx(0.005 * 0.5)
    assert s["risk"]["risk_per_trade"] == 0.005  # réglages d'origine intacts
