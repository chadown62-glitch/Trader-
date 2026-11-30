"""Faisabilité à 30 € : compte ordre par ordre fidèle à core.run sans contrainte, minimums, pas, reliquats, plancher,
frein, changement de réglage, poche de fonds, change, pupitre de R2 rapide (données construites, aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.scalp import core, desk
from sentinelle.scalp import faisabilite_30 as F

DAY = core.DAY_MS


def _tables(n=400, symbols=("AAAUSDT", "BBBUSDT", "CCCUSDT", "DDDUSDT"), seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.RangeIndex(18_000, 18_000 + n)
    closes = pd.DataFrame({s: 10 * np.exp(np.cumsum(rng.normal(0.002 * (i + 1), 0.04, n))) for i, s in enumerate(symbols)}, index=idx)
    opens = closes.shift(1).fillna(closes.iloc[0])
    lows = np.minimum(opens, closes) * 0.97
    return opens, closes, lows


RULES = core.CoreRules(lookback_days=7, top=2, trailing_stop=0.1, vol_target=0.5, trend_days=50)


def test_the_unconstrained_book_reproduces_core_run_order_for_order():
    opens, closes, lows = _tables()
    start, end = int(opens.index[60]) * DAY, int(opens.index[-1] + 1) * DAY
    ref = core.run(opens, closes, start, end, 1000.0, RULES, lows=lows)
    book = F.Book(1000.0, {}, lots=False)
    rank, vol = core.signals(closes, RULES)
    curve = []
    for d in [d for d in closes.index if start // DAY <= d < end // DAY]:
        F.core_day(book, d, RULES, rank, vol, opens, closes, lows)
        curve.append(book.value(closes.loc[d]))
    assert np.allclose(curve, [v for _, v in ref["curve"]], rtol=0, atol=1e-9)
    assert book.n["achats"] + book.n["ventes"] == len(ref["trades"]) and book.n["achats"] > 10


def test_buys_under_the_platform_minimum_or_the_project_floor_are_refused_and_cash_is_kept():
    m = {"XUSDT": F.Market(step=0.01, min_qty=0.01, min_notional=5.0)}
    book = F.Book(30.0, m, lots=True, floor=lambda d: 10.0)
    assert not book.buy("XUSDT", 4.0, 2.0, 0.001, 0) and book.n["achats_refuses_minimum_plateforme"] == 1
    assert not book.buy("XUSDT", 8.0, 2.0, 0.001, 0) and book.n["achats_refuses_plancher_projet"] == 1
    assert book.cash == 30.0 and not book.units
    assert book.buy("XUSDT", 12.345, 2.0, 0.001, 0) and book.cash == pytest.approx(30.0 - 12.34)  # 6,17 unités au pas de 0,01
    assert not book.buy("ZUSDT", 20.0, 1.0, 0.001, 0) and book.n["achats_regles_inconnues"] == 1


def test_the_step_leaves_dust_that_is_counted_and_rejoins_the_next_buy():
    m = {"XUSDT": F.Market(step=1.0, min_qty=1.0, min_notional=5.0)}
    book = F.Book(100.0, m, lots=True)
    book.buy("XUSDT", 20.0, 2.0, 0.01, 0)  # 10 achetées, 9,9 reçues après frais
    assert book.units["XUSDT"] == pytest.approx(9.9)
    assert book.close("XUSDT", 2.0, 0.01) is False  # 9 vendues, 0,9 restent : reliquat
    assert book.dust["XUSDT"] == pytest.approx(0.9) and book.dust_value(pd.Series({"XUSDT": 2.0})) == pytest.approx(1.8)
    book.buy("XUSDT", 20.0, 2.0, 0.01, 1)
    assert "XUSDT" not in book.dust and book.units["XUSDT"] == pytest.approx(9.9 + 0.9)


def test_a_sale_under_the_minimum_is_impossible_and_the_whole_lot_becomes_dust():
    m = {"XUSDT": F.Market(step=0.1, min_qty=0.1, min_notional=5.0)}
    book = F.Book(100.0, m, lots=True)
    book.buy("XUSDT", 6.0, 1.0, 0.0, 0)
    book.close("XUSDT", 0.5, 0.0)  # 6 × 0,5 = 3 < 5 : rien n'est vendu
    assert book.n["ventes_impossibles_sous_minimum"] == 1 and book.dust["XUSDT"] == pytest.approx(6.0) and not book.units


def test_curve_stats_take_the_initial_capital_as_first_peak():
    eq = pd.Series([24.0, 24.0], index=pd.to_datetime(["2024-01-01", "2024-01-02"]))
    st = F.curve_stats(eq, 30.0)
    assert st["drawdown_max"] == pytest.approx(0.2) and not st["drawdown_conforme"]


def _plan(opens, configs, by_year, exposure=None, days=None):
    days = np.asarray(days if days is not None else opens.index[60:], dtype=int)
    exposure = exposure or {k: pd.Series(1.0, index=opens.index) for k in range(len(configs))}
    return F.R2Plan(days=days, config_by_year=by_year, configs=configs, exposure=exposure, rg=pd.Series(0.0, index=opens.index))


def test_a_single_unconstrained_setting_replays_core_run_up_to_the_conversion_fees():
    opens, closes, lows = _tables()
    cfg = {"universe": "test", "rules": RULES, "mix": 1.0, "brake": None}
    days = opens.index[60:]
    years = sorted(set(pd.to_datetime(days.to_numpy() * DAY, unit="ms").year))
    plan = _plan(opens, [cfg], {y: 0 for y in years})
    fx = pd.Series(1.0, index=pd.RangeIndex(17_000, 19_000))
    res = F.replay_r2(plan, (opens, closes, lows), None, fx, {}, F.SCENARIOS["S0 sans contrainte"], capital_eur=30.0)
    ref = core.run(opens, closes, int(days[0]) * DAY, int(days[-1] + 1) * DAY, 30.0 * (1 - F.FX_FEE), RULES, lows=lows)
    assert res["statistiques"]["capital_final_eur"] == pytest.approx(ref["final_equity"] * (1 - F.FX_FEE), rel=1e-12)
    assert res["evenements"]["changements_de_reglage"] == 0


def test_a_setting_change_sells_everything_and_the_fund_pocket_follows_the_scenario():
    opens, closes, lows = _tables()
    a = {"universe": "t", "rules": RULES, "mix": 1.0, "brake": None}
    b = {"universe": "t", "rules": core.CoreRules(lookback_days=14, top=1), "mix": 0.5, "brake": None}
    days = opens.index[60:]
    years = sorted(set(pd.to_datetime(days.to_numpy() * DAY, unit="ms").year))
    plan = _plan(opens, [a, b], {years[0]: 0, years[1]: 1})
    plan.rg = pd.Series(0.001, index=opens.index)  # fonds : +0,1 % par jour
    fx = pd.Series(1.0, index=pd.RangeIndex(17_000, 19_000))
    frac = F.replay_r2(plan, (opens, closes, lows), None, fx, {}, F.SCENARIOS["S0 sans contrainte"])
    idle = F.replay_r2(plan, (opens, closes, lows), None, fx, {}, {"lots": False, "floor": False, "etf": "liquidités"})
    assert frac["evenements"]["changements_de_reglage"] == 1 and idle["evenements"]["changements_de_reglage"] == 1
    assert frac["statistiques"]["capital_final_eur"] != idle["statistiques"]["capital_final_eur"]


def test_the_brake_sells_half_of_each_position_and_buys_it_back_when_it_ends():
    opens, closes, lows = _tables()
    cfg = {"universe": "t", "rules": core.CoreRules(lookback_days=7, top=2), "mix": 1.0, "brake": 0.15}
    days = opens.index[60:]
    years = sorted(set(pd.to_datetime(days.to_numpy() * DAY, unit="ms").year))
    exposure = pd.Series(1.0, index=opens.index)
    exposure.loc[18_150:18_199] = 0.5
    plan = _plan(opens, [cfg], {y: 0 for y in years}, {0: exposure})
    fx = pd.Series(1.0, index=pd.RangeIndex(17_000, 19_000))
    res = F.replay_r2(plan, (opens, closes, lows), None, fx, {}, F.SCENARIOS["S0 sans contrainte"])
    assert res["evenements"]["freins"] == 1 and res["evenements"]["fins_de_frein"] == 1
    no = F.replay_r2(_plan(opens, [dict(cfg, brake=None)], {y: 0 for y in years}), (opens, closes, lows), None, fx, {},
                     F.SCENARIOS["S0 sans contrainte"])
    assert res["statistiques"]["capital_final_eur"] != no["statistiques"]["capital_final_eur"]


def test_the_dated_exchange_rate_moves_the_euro_value_of_an_idle_account():
    opens, closes, lows = _tables()
    cfg = {"universe": "t", "rules": core.CoreRules(lookback_days=7, top=1), "mix": 0.0, "brake": None}  # tout en fonds
    days = opens.index[60:]
    years = sorted(set(pd.to_datetime(days.to_numpy() * DAY, unit="ms").year))
    plan = _plan(opens, [cfg], {y: 0 for y in years})
    fx = pd.Series(np.linspace(1.10, 1.21, 2000), index=pd.RangeIndex(17_000, 19_000))  # l'euro monte : le dollar perd
    res = F.replay_r2(plan, (opens, closes, lows), None, fx, {}, {"lots": True, "floor": True, "etf": "liquidités"})
    flat = F.replay_r2(plan, (opens, closes, lows), None, fx, {}, {"lots": True, "floor": True, "etf": "liquidités"}, in_eur=False)
    assert res["statistiques"]["capital_final_eur"] < flat["statistiques"]["capital_final_eur"]
    assert flat["statistiques"]["capital_final_eur"] == pytest.approx(30 * (1 - F.FX_FEE) ** 2)


def test_the_rapide_desk_with_30_euros_cannot_open_any_position():
    t0 = pd.Timestamp("2024-09-02", tz="UTC").value // 10**6
    rows = [{"decided_at": t0 + i * 6 * 3_600_000, "exit_ms": t0 + i * 6 * 3_600_000 + 3_600_000, "symbol": f"S{i % 3}USDC",
             "setup": "cassure", "risk_pct": 0.02, "net_return": 0.01, "r": 0.5, "outcome": "gain"} for i in range(40)]
    cands = pd.DataFrame(rows)
    take = np.ones(len(cands), bool)
    fx = pd.Series(1.10, index=pd.RangeIndex(19_000, 20_500))
    small = F.replay_rapide(cands, take, t0, t0 + 20 * DAY, fx, 30.0)
    assert small["transactions"] == 0 and small["plafond_par_position_usdc"] < 10
    assert small["refus"] == {"capital disponible insuffisant": 40}
    big = F.replay_rapide(cands, take, t0, t0 + 20 * DAY, fx, 100.0)
    assert big["transactions"] > 0 and big["statistiques"]["capital_final_eur"] > 100 * (1 - F.FX_FEE) ** 2
    assert desk.Profile().max_position == 0.30


def test_the_published_market_rules_are_read_without_network():
    markets, src = F.load_markets()
    assert markets["BTCUSDT"].min_notional == 5.0 and markets["BTCUSDT"].step > 0 and src["paires"] == 42
    assert src["sha256"] and src["releve_utc"].startswith("2026-11-24")


def test_before_the_pair_is_listed_the_first_published_close_is_used():
    fx = pd.Series([1.12, 1.13], index=[18_265, 18_266])
    assert F.rate(fx, 18_263) == 1.12 and F.rate(fx, 18_266) == 1.13 and F.rate(fx, 18_300) == 1.13


# -- version 1.1 : reliquats revendus dès qu'ils respectent le minimum ---------------------------------------------------
def test_v1_1_an_orphan_balance_is_sold_as_soon_as_it_meets_the_minimum():
    m = {"EOSUSDT": F.Market(step=0.1, min_qty=0.1, min_notional=5.0)}
    book = F.Book(0.0, m, lots=True)
    book.dust["EOSUSDT"] = 1.2985  # reliquat de la revue : 4,54 USDT à 3,4967
    assert book.sellable_dust_value(pd.Series({"EOSUSDT": 3.4967})) == 0.0
    book.sell_orphans(pd.Series({"EOSUSDT": 3.4967}), 0.001)
    assert book.dust["EOSUSDT"] == pytest.approx(1.2985) and book.cash == 0.0
    assert book.sellable_dust_value(pd.Series({"EOSUSDT": 4.2})) == pytest.approx(1.2 * 4.2)
    book.sell_orphans(pd.Series({"EOSUSDT": 4.2}), 0.001)  # 1,2 au pas de 0,1 : 5,04 USDT ≥ 5
    assert book.cash == pytest.approx(1.2 * 4.2 * 0.999) and book.dust["EOSUSDT"] == pytest.approx(0.0985)
    assert book.n["reliquats_revendus"] == 1


def test_v1_1_the_1_0_replay_keeps_its_published_counters(monkeypatch):
    opens, closes, lows = _tables()
    cfg = {"universe": "t", "rules": RULES, "mix": 1.0, "brake": None}
    days = opens.index[60:]
    years = sorted(set(pd.to_datetime(days.to_numpy() * DAY, unit="ms").year))
    plan = _plan(opens, [cfg], {y: 0 for y in years})
    fx = pd.Series(1.0, index=pd.RangeIndex(17_000, 19_000))
    markets = {s: F.Market(step=0.01, min_qty=0.01, min_notional=5.0) for s in opens.columns}
    new = F.replay_r2(plan, (opens, closes, lows), None, fx, markets, F.SCENARIOS["S1 règles de la plateforme"], capital_eur=12.0)
    monkeypatch.setattr(F, "VERSION", "1.0")
    old = F.replay_r2(plan, (opens, closes, lows), None, fx, markets, F.SCENARIOS["S1 règles de la plateforme"], capital_eur=12.0)
    assert "reliquats_revendus" not in old["ordres"]
    assert set(old["ordres"]) <= set(new["ordres"]) and old["evenements"] == new["evenements"]


def test_v1_1_a_delisted_dust_without_price_is_worth_nothing_not_nan():
    book = F.Book(0.0, {"XUSDT": F.Market(step=1.0, min_qty=1.0, min_notional=5.0)}, lots=True)
    book.dust["XUSDT"] = 10.0
    assert book.sellable_dust_value(pd.Series({"XUSDT": np.nan})) == 0.0
    book.sell_orphans(pd.Series({"XUSDT": np.nan}), 0.001)
    assert book.dust["XUSDT"] == 10.0 and book.cash == 0.0
