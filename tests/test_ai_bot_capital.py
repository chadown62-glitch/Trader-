"""Le bot fictif avec 30, 50 ou 70 € de départ, gains réinvestis : régularité (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import bot_capital as C

WEEK = 7 * 86_400_000
T0 = 1_600_000_000_000


def _period(start_week, initial, weekly_values, halted=False):
    start = T0 + start_week * WEEK
    eq = [[start + (i + 1) * WEEK, v] for i, v in enumerate(weekly_values)]
    return {"start": start, "end": start + len(weekly_values) * WEEK, "initial": initial,
            "final_equity": weekly_values[-1], "halted": halted, "equity": eq}


def test_the_weekly_curve_chains_the_periods():
    p1 = _period(0, 30.0, [31.0, 32.0])
    p2 = _period(2, 32.0, [33.0, 30.0])
    curve = C.weekly_curve([p1, p2])
    assert list(curve.round(6)) == [30.0, 31.0, 32.0, 33.0, 30.0]


def test_a_steadily_rising_bot_is_always_profitable_over_52_weeks():
    values = list(30.0 * 1.002 ** np.arange(1, 121))
    reg = C.regularity([_period(0, 30.0, values)])
    assert reg["toujours_rentable_sur_52_semaines"] is True
    assert reg["fenetres_52_semaines"]["part_en_perte"] == 0.0 and reg["fenetres_52_semaines"]["n"] == 121 - 52
    assert reg["perte_max_pct"] == pytest.approx(0.0) and reg["periodes_perdantes"] == 0


def test_a_losing_year_breaks_the_guarantee_and_losses_are_counted_in_euros():
    up = list(np.linspace(30.5, 40.0, 60))
    down = list(np.linspace(39.5, 32.0, 60))
    reg = C.regularity([_period(0, 30.0, up), _period(60, 40.0, down)])
    assert reg["toujours_rentable_sur_52_semaines"] is False
    assert reg["fenetres_52_semaines"]["part_en_perte"] > 0 and reg["fenetres_52_semaines"]["pire"] < 0
    assert reg["perte_max_euros"] == pytest.approx(8.0) and reg["perte_max_pct"] == pytest.approx(8.0 / 40.0)
    assert reg["periodes_perdantes"] == 1 and reg["pire_periode"] == pytest.approx(32.0 / 40.0 - 1)
    assert reg["volatilite_annuelle"] > 0


def test_too_small_orders_are_counted_whatever_the_exact_risk():
    refus = {"Gestionnaire de risque : Ordre trop petit pour la plateforme (minimum 5 USDT, stop compris). Au minimum, le risque serait de 1.14 % du capital": 5,
             "Gestionnaire de risque : Ordre trop petit pour la plateforme (minimum 5 USDT, stop compris). Au minimum, le risque serait de 2.28 % du capital": 2,
             "Espérance insuffisante selon l'IA (+0.17 R, seuil +0.40 R)": 9}
    assert C.too_small(refus) == 7


def _series(n, seed, base):
    rng = np.random.default_rng(seed)
    close = base * np.exp(np.cumsum(rng.normal(0.0004, 0.02, n)))
    ts = np.arange(n, dtype=np.int64) * 14_400_000 + 1_577_836_800_000
    return pd.DataFrame({"ts": ts, "open": close * (1 - 0.002), "high": close * 1.01, "low": close * 0.99, "close": close,
                         "volume": rng.uniform(100, 200, n)})


def test_the_measure_replays_the_real_bot_from_the_requested_capital():
    series = {"BTC/USDT": _series(1900, 1, 30_000.0), "ETH/USDT": _series(1900, 2, 2_000.0)}
    ts = series["BTC/USDT"]["ts"].to_numpy()
    models = [{"origine": "a", "model": None, "start": int(ts[1650]), "end": int(ts[1750]), "verdict": "aucun"},
              {"origine": "b", "model": None, "start": int(ts[1750]), "end": int(ts[1850]), "verdict": "aucun"}]
    res = C.measure(series, models, 50.0, 0.10)
    assert res["periodes"][0]["initial"] == 50.0
    assert res["periodes"][1]["initial"] == pytest.approx(res["periodes"][0]["final"])
    assert set(res["regularite"]) >= {"perte_max_euros", "fenetres_52_semaines", "toujours_rentable_sur_52_semaines"}
    assert isinstance(res["refus_ordre_trop_petit"], int)
