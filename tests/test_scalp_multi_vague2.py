"""Programme multi-actifs, vague 2 : agrégation horaire, exécution à l'ouverture suivante, stops, fin du jour UTC,
abstention, sélection glissante sans relecture, concentration et faisabilité à 30 €, sur données construites (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.scalp import multi_vague2 as V

T0 = 1_640_995_200_000  # 2022-01-01 00:00 UTC


def _frame(closes, highs=None, lows=None, opens=None):
    c = np.asarray(closes, float)
    o = np.asarray(opens if opens is not None else np.r_[c[0], c[:-1]], float)
    h = np.asarray(highs if highs is not None else np.maximum(o, c) + 0.2, float)
    lo = np.asarray(lows if lows is not None else np.minimum(o, c) - 0.2, float)
    return pd.DataFrame({"o": o, "h": h, "l": lo, "c": c, "v": 1.0}, index=pd.Index(T0 + np.arange(len(c)) * V.HOUR_MS, name="t"))


def _calm(n):
    return 100 + 0.1 * np.sin(np.arange(n))  # amplitude d'environ 0,4 par heure, aucun signal de cassure


def _cfg(fam, p, sortie="temps", filtre="sans_filtre"):
    return next(c for c in V.configs() if c["famille"] == fam and c["parametre"] == p and c["sortie"] == sortie and c["filtre"] == filtre)


def test_hourly_bars_keep_the_first_open_the_last_close_and_the_extremes():
    t = T0 + np.arange(120) * 60_000
    full = pd.DataFrame({"t": t, "o": np.arange(120.0), "h": np.arange(120.0) + 1, "l": np.arange(120.0) - 1,
                         "c": np.arange(120.0) + 0.5, "v": 1.0, "taker_buy": 0.0})
    full.loc[60:119, ["o", "h", "l", "c"]] = np.nan  # deuxième heure sans aucune cotation
    full = pd.concat([full, pd.DataFrame({"t": [T0 + 120 * 60_000], "o": [7.0], "h": [8.0], "l": [6.0], "c": [7.5], "v": [2.0], "taker_buy": [0.0]})])
    hb = V.hourly_from_minutes(full.reset_index(drop=True))
    assert hb.iloc[0][["o", "h", "l", "c", "v"]].tolist() == [0.0, 60.0, -1.0, 59.5, 60.0]
    assert hb.iloc[1][["o", "c", "v"]].tolist() == [59.5, 59.5, 0.0]  # heure vide : bougie plate à la clôture précédente
    assert hb.iloc[2][["o", "c"]].tolist() == [7.0, 7.5]


def test_a_breakout_enters_at_the_next_open_pays_both_sides_and_leaves_after_48_hours():
    c = np.r_[_calm(800), np.full(80, 106.0)]
    c[800] = 105.0  # cassure à la clôture de l'heure 800
    o = np.r_[c[0], c[:-1]]
    o[801] = 106.0
    f = V.features(_frame(c, opens=o), _frame(c, opens=o))
    sim = V.simulate(f, _cfg("B_cassure", 24), 0.001)
    assert sim["entries"][801] == 1 and sim["entries"][:801].sum() == 0 and sim["ret"][800] == 0.0
    assert sim["trades"][0] == pytest.approx(o[849] / o[801] * 0.999 ** 2 - 1)  # sortie à l'ouverture de l'heure 849
    assert not sim["held_open"][849] and sim["held_open"][848]


def test_a_stop_inside_the_hour_exits_at_the_stop_and_a_gap_below_it_exits_at_the_open():
    c = np.r_[_calm(800), np.full(10, 106.0)]
    c[800] = 105.0
    o = np.r_[c[0], c[:-1]]
    lows = np.minimum(o, c) - 0.2
    f0 = V.features(_frame(c, opens=o, lows=lows), _frame(c))
    entry = o[801]  # achat à l'ouverture de l'heure qui suit la cassure
    stop = entry - V.PROTECT_ATR * f0["atr"][800]
    lows[803] = stop - 1.0  # le stop est touché pendant l'heure 803
    f = V.features(_frame(c, opens=o, lows=lows), _frame(c))
    assert V.simulate(f, _cfg("B_cassure", 24), 0.0)["trades"][0] == pytest.approx(stop / entry - 1)
    o2 = o.copy()
    o2[803], lows[803] = stop - 2.0, stop - 3.0  # ouverture déjà sous le stop
    f2 = V.features(_frame(c, opens=o2, lows=lows), _frame(c))
    assert V.simulate(f2, _cfg("B_cassure", 24), 0.0)["trades"][0] == pytest.approx((stop - 2.0) / entry - 1)


def test_the_intraday_family_leaves_at_the_first_open_of_the_next_utc_day():
    n = 24 * 40
    c = _calm(n)
    k = 24 * 35 + 10  # 10 h UTC du 36e jour
    c[k:] = c[k:] + 3.0  # bond au-dessus de l'ouverture du jour + 0,5 × amplitude de la veille
    f = V.features(_frame(c), _frame(c))
    sim = V.simulate(f, _cfg("C_volatilite_jour", 0.5), 0.0)
    first = int(np.argmax(sim["entries"]))
    assert first == k + 1
    assert sim["held_open"][24 * 36 - 1] and not sim["held_open"][24 * 36]  # vendu à 00:00 UTC du jour suivant
    assert sim["entries"][first + 1:24 * 36].sum() == 0  # une seule entrée par jour


def test_the_abstention_filter_only_reads_the_previous_btc_daily_closes():
    days = 120
    btc = np.r_[np.linspace(200, 100, 60 * 24), np.linspace(100, 300, 60 * 24)]
    f = V.features(_frame(_calm(days * 24)), _frame(btc))
    later = btc.copy()
    later[100 * 24:101 * 24] = 1.0  # le 101e jour s'effondre pendant la journée
    g = V.features(_frame(_calm(days * 24)), _frame(later))
    assert np.array_equal(f["regime_ok"][:101 * 24], g["regime_ok"][:101 * 24])  # même jour : rien ne change
    assert not f["regime_ok"][30 * 24] and f["regime_ok"][110 * 24]


def _sleeve(cols, start="2020-09-01", end="2026-08-31"):
    idx = pd.date_range(start, end, freq="D")
    r = pd.DataFrame({k: fn(idx) for k, fn in enumerate(cols)}, index=idx)
    return {"r": r, "exp": (r != 0).astype(float), "entries": (r != 0).astype(int), "labels": [f"c{k}" for k in range(len(cols))], "side": 0.001}


def test_the_walk_forward_choice_reads_only_the_trailing_year_and_holds_cash_without_a_positive_sharpe():
    rng = np.random.default_rng(1)
    noise = rng.normal(0, 0.01, 2192)
    good_past = lambda idx: np.where(idx < pd.Timestamp("2021-09-01"), 0.004, -0.004)[: len(idx)] + noise[: len(idx)]  # noqa: E731
    good_future = lambda idx: np.where(idx < pd.Timestamp("2021-09-01"), -0.004, 0.004)[: len(idx)] + noise[: len(idx)]  # noqa: E731
    wf = V.walk_forward(_sleeve([good_past, good_future]), V.rebalance_dates("2021-09-01", "2021-12-31"))
    assert wf["choix"][0]["choix"] == "c0"  # le futur favorable à c1 n'est pas lu
    flat = V.walk_forward(_sleeve([lambda idx: -0.001 + noise[: len(idx)] * 0]), V.rebalance_dates("2021-09-01", "2021-12-31"))
    assert flat["choix"][0]["choix"] == "liquidités" and (flat["r"] == 0).all()


def test_concentration_takes_the_best_recent_sleeve_and_the_30_euro_feasibility_uses_the_10_euro_floor():
    idx = pd.date_range("2021-09-01", "2022-03-31", freq="D")
    rng = np.random.default_rng(2)
    mk = lambda mu: {"r": pd.Series(mu + rng.normal(0, 0.01, len(idx)), index=idx), "exp": pd.Series(1.0, index=idx),  # noqa: E731
                     "entries": pd.Series(0, index=idx)}
    p = V.concentrate({"BTC": mk(-0.003), "ETH": mk(0.004)}, {"BTC": 0.001, "ETH": 0.001})
    assert {c["poche"] for c in p["choix"][8:]} == {"ETH"}
    assert V.feasibility_30("P2", 1.2)["statut"] == "irréalisable"
    assert V.feasibility_30("P1", 0.99)["statut"].startswith("irréalisable")
    assert V.feasibility_30("P3", 0.40)["statut"] == "faisable" and V.feasibility_30("P3", 0.30)["statut"] == "interrompu"


def test_the_budget_is_finite_and_fixed():
    cfgs = V.configs()
    assert len(cfgs) == 32 and len({c["nom"] for c in cfgs}) == 32
    assert {c["famille"] for c in cfgs} == set(V.FAMILIES) and {c["filtre"] for c in cfgs} == set(V.FILTERS)


def test_no_configuration_earns_on_a_driftless_walk_without_costs():
    """Contrôle de non-lecture du futur : sur des prix martingales, l'espérance par transaction reste nulle."""
    rng = np.random.default_rng(7)
    n, sg = 24 * 400, 0.008
    c = 100 * np.exp(np.cumsum(rng.normal(-sg ** 2 / 2, sg, n)))
    o = np.r_[c[0], c[:-1]]
    w = np.abs(rng.normal(0, sg / 2, n))
    f = V.features(_frame(c, highs=np.maximum(o, c) * np.exp(w), lows=np.minimum(o, c) * np.exp(-w), opens=o), _frame(c, opens=o))
    trades = np.concatenate([V.simulate(f, cfg, 0.0)["trades"] for cfg in V.configs() if cfg["filtre"] == "sans_filtre"])
    assert len(trades) > 1000 and abs(trades.mean()) < 3 * trades.std() / np.sqrt(len(trades))


# -- version 1.1 (revue du 28 novembre sur 23a1688) -------------------------------------------------------------------
def _quoted_frame(closes, quoted):
    fr = _frame(closes)
    fr["cote"] = np.asarray(quoted, bool)
    return fr


def test_v11_never_trades_on_a_fabricated_hour_and_defers_execution_to_the_next_quoted_open():
    c = np.r_[_calm(30), 105.0, 105.0, np.full(10, 120.0)]  # cassure à 105, heure suivante absente (bougie plate), reprise à 120
    quoted = np.ones(len(c), bool)
    quoted[31] = False
    fr = _quoted_frame(c, quoted)
    fr.loc[fr.index[31], ["o", "h", "l", "c"]] = 105.0
    fr.loc[fr.index[32], ["o", "h", "l"]] = [120.0, 120.2, 119.8]  # bougie de reprise cohérente
    f = V.features(fr, fr)
    cfg = _cfg("B_cassure", 24)
    old = V.simulate(f, cfg, 0.0)
    assert old["entries"][31] == 1 and old["ret"][32] == pytest.approx(120 / 105 - 1)  # la v1.0 achetait l'heure fabriquée
    new = V.simulate_v11(f, cfg, 0.0)
    assert new["entries"][31] == 0 and new["entries"][32] == 1 and new["ret"][32] == pytest.approx(0.0, abs=1e-12)


def test_v11_liquidates_the_terminal_position_with_fees_and_counts_it():
    c = np.r_[_calm(30), 105.0, 105.0]
    o = np.r_[c[0], c[:-1]]
    fr = _frame(c, opens=o)
    f = V.features(fr, fr)
    cfg = _cfg("B_cassure", 24)
    assert V.simulate(f, cfg, 0.01)["trades"][-1] == pytest.approx(0.99 - 1)  # v1.0 : position ouverte comptée sans vente
    new = V.simulate_v11(f, cfg, 0.01)
    assert new["trades"][-1] == pytest.approx(0.99 * 0.99 - 1) and np.prod(1 + new["ret"]) == pytest.approx(0.9801)


def _source(n, trades, rets, quoted=None):
    ret = np.zeros(n)
    held = np.zeros(n, bool)
    for tr, r in zip(trades, rets):
        a, b = tr[0], tr[1]
        ret[a:b + 1] = r
        held[a:b] = True
    return {"ret": ret, "held_open": held, "trades": trades, "o": np.full(n, 100.0), "c": np.full(n, 100.0),
            "quoted": np.ones(n, bool) if quoted is None else quoted, "side": 0.01}


def test_v11_a_switch_never_inherits_a_position_bought_before_it():
    n = 100
    b = _source(n, [(10, 30, -0.25), (40, 45, 0.0)], [-0.0136, 0.01])  # achat de B avant le changement (heure 20)
    st = V.stitch_hourly({"A": _source(n, [], []), "B": b}, [(0, 20, "A"), (20, 60, "B")], n)
    assert st["ret"][20:40].sum() == 0.0 and st["entries"][20:40].sum() == 0  # le lot historique de B n'est pas repris
    assert st["entries"][40] == 1 and len(st["trades"]) == 1


def test_v11_an_open_position_is_sold_at_the_first_quoted_open_after_the_segment():
    n = 60
    quoted = np.ones(n, bool)
    quoted[30:33] = False
    a = _source(n, [(10, 50, 0.0)], [0.0], quoted)
    a["o"][33], a["c"][32] = 90.0, 100.0
    st = V.stitch_hourly({"A": a}, [(0, 30, "A"), (30, 60, None)], n)
    assert st["trades"][0][1] == 33 and st["ret"][33] == pytest.approx(0.9 * 0.99 - 1)


def test_v11_the_30_euro_portfolio_refuses_a_buy_under_the_10_euro_floor():
    n = 50
    src = _source(n, [(5, 10, None), (20, 25, None)], [0.0, 0.0])
    src["ret"][10], src["ret"][25] = -0.8, 1.0  # 30 € → 6 €, puis un achat qui aurait doublé le capital
    st = V.stitch_hourly({"BTC": src}, [(0, n, "BTC")], n, floor=(30.0, 10.0))
    assert st["achats_refuses"] == 1 and len(st["trades"]) == 1 and 30 * np.prod(1 + st["ret"]) == pytest.approx(6.0)


def test_v11_doubled_costs_also_apply_inside_the_fund_sleeves():
    rng = np.random.default_rng(3)
    days = pd.date_range("2019-01-01", V.LAST_DAY, freq="D")
    net = 0.002 + rng.normal(0, 0.005, len(days))
    x = {"dates": days, "o": np.full(len(days) + 1, 100.0), "c": np.full(len(days) + 1, 100.0), "pos": np.ones((len(days), 1)),
         "net": net[:, None], "net2": (net - 0.001)[:, None], "labels": ["toujours_long"]}
    one, two = V.fund_sleeve_v11(x, 1), V.fund_sleeve_v11(x, 2)
    mid = pd.Timestamp("2022-01-15")
    assert one["r"][mid] == pytest.approx(net[days.get_loc(mid)]) and two["r"][mid] == pytest.approx(net[days.get_loc(mid)] - 0.001)


# -- version 1.2 (réexamen du 28 novembre sur 1bbe3b1) -----------------------------------------------------------------
def _switch_sources(n=12):
    a = _source(n, [(1, 10, None, False)], [0.0])
    a["side"], a["o"][3], a["c"][2] = 0.0, 25.0, 100.0  # A vendue au changement : ouverture 25 contre 100 à la clôture
    b = _source(n, [(3, 5, None, False)], [0.0])
    b["side"] = 0.0
    b["ret"][5] = 1.0  # B achetée à la même ouverture double à sa sortie
    return {"A": a, "B": b}, [(0, 3, "A"), (3, n, "B")]


def test_v12_the_30_euro_floor_counts_the_sale_at_the_same_open_before_buying():
    sources, segments = _switch_sources()
    old = V.stitch_hourly(sources, segments, 12, floor=(30.0, 10.0), version="1.1")
    assert old["achats_refuses"] == 0 and 30 * np.prod(1 + old["ret"]) == pytest.approx(15.0)  # ce que donnait la 1.1
    new = V.stitch_hourly(sources, segments, 12, floor=(30.0, 10.0))
    assert new["achats_refuses"] == 1 and 30 * np.prod(1 + new["ret"]) == pytest.approx(7.5)


def test_v12_restitching_a_single_sleeve_reproduces_it():
    sources, segments = _switch_sources()
    inner = V.stitch_hourly(sources, segments, 12)
    assert [t[0] for t in inner["trades"]] == [1, 3] and np.prod(1 + inner["ret"]) == pytest.approx(0.5)
    sleeve = {**inner, "o": np.full(12, 100.0), "c": np.full(12, 100.0), "quoted": np.ones(12, bool), "side": 0.0}
    assert np.prod(1 + V.stitch_hourly({"S": sleeve}, [(0, 12, "S")], 12, version="1.1")["ret"]) == pytest.approx(0.25)  # 1.1
    outer = V.stitch_hourly({"S": sleeve}, [(0, 12, "S")], 12)
    assert np.allclose(outer["ret"], inner["ret"]) and len(outer["trades"]) == 2


def test_v12_an_intrahour_stop_at_the_switch_hour_yields_to_the_sale_at_the_open():
    n = 10
    a = _source(n, [(1, 3, None, False)], [0.0])
    a["side"], a["ret"][3] = 0.0, -0.40  # stop intrahoraire à 60 pendant l'heure du changement, ouverture à 100
    assert np.prod(1 + V.stitch_hourly({"A": a}, [(0, 3, "A"), (3, n, None)], n, version="1.1")["ret"]) == pytest.approx(0.6)
    st = V.stitch_hourly({"A": a}, [(0, 3, "A"), (3, n, None)], n)
    assert np.prod(1 + st["ret"]) == pytest.approx(1.0) and st["trades"][0][3] is True  # vente à l'ouverture du changement
