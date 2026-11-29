"""Calibrateur memecoin : comptabilité des ventes partielles (28 novembre 2026).

Le calibrateur historique (« position ») crédite une tranche au ratio net de liquidation de la position entière multiplié
par la part vendue : les frais réseau fixes et l'impact de chaque vente partielle sont réduits dans la même proportion.
La comptabilité « slice » valorise chaque vente sur la quantité réellement vendue, comme memecoin_simulator._sell.
Données construites, aucun réseau."""

import numpy as np
import pytest

from sentinelle.dmh import memecoin_calibrator as C
from sentinelle.dmh import memecoin_simulator as SIM
from sentinelle.dmh import memecoin_strategies as ms

PRICE = np.array([1.0, 1.0, 1.30, 1.30, 3.20, 3.20, 2.40, 2.40])  # couverture à 1,25×, palier à x3, puis repli


def _simulator(price, liq, net, size, policy):
    """Mêmes décisions causales, chaque vente valorisée par memecoin_simulator.value sur la quantité vendue et chaque
    décision prise sur le lot restant (marque / coût restant), comme la session. Une vente invendable attend ; une
    tranche partielle invendable est remplacée par un stop du lot entier quand le lot restant touche le stop sur cette
    observation (memecoin_simulator._execute_sell, #206)."""
    mid1 = float(C.entry(np.array([size]), np.array([liq[1]]), np.array([net[1]]))[0])
    qty, basis, cash, pos, pending = mid1 / price[1], size, 0.0, {"high": 1.0, "stage": 0}, None
    for t in range(2, len(price)):
        point = {"price": price[t], "liquidity_usd": liq[t]}
        if pending is not None:
            why, share = pending
            proceeds = SIM.value(qty * share, point, net[t])[0]
            if proceeds <= 0:
                rest = SIM.value(qty, point, net[t])[0] / basis
                if share < 1 and ms.exit_decision(dict(pos), rest, policy) == ("stop_loss", 1.0):
                    pending = ("stop_loss", 1.0)
                continue
            cash += proceeds
            basis -= basis * share
            qty -= qty * share
            pending = None
            pos["stage"] += why == "take_profit"
            if share >= 1.0:
                qty = 0.0
                break
        d = ms.exit_decision(pos, SIM.value(qty, point, net[t])[0] / basis, policy)
        pending = d if d is not None else None
    if qty > 0:
        cash += max(0.0, SIM.value(qty, {"price": price[-1], "liquidity_usd": liq[-1]}, net[-1])[0])
    return cash / size - 1


def _one(price, liq, net):
    return C.Paths(strategy=np.array([0]), regime=np.array([0]), price=price[None, :], liquidity=liq[None, :],
                   network=net[None, :], confidence=np.array([0.5]))


@pytest.mark.parametrize("size,network,gap", [(1.5, C.NETWORK_USD, 0.00267), (1.5, 20 * C.NETWORK_USD, 0.05333)])
def test_partial_sales_pay_their_own_network_fee_like_the_simulator(size, network, gap):
    liq, net = np.full(len(PRICE), 50_000.0), np.full(len(PRICE), network)
    legacy, events = C.trade_return(PRICE, liq, net, size, ms.CALIBRATED)
    assert [e[1] for e in events] == ["take_profit", "take_profit"]  # deux ventes partielles, puis liquidation finale
    sim = _simulator(PRICE, liq, net, size, ms.CALIBRATED)
    fixed, _ = C.trade_return(PRICE, liq, net, size, ms.CALIBRATED, sale_accounting="slice")
    assert fixed == pytest.approx(sim, abs=1e-12)  # la comptabilité par tranche reproduit celle du simulateur
    assert legacy - sim == pytest.approx(gap, abs=1e-5)  # l'ancienne comptabilité surestime le rendement net


def test_the_vectorised_and_scalar_replays_agree_on_the_slice_accounting():
    paths = C.generate(11, paths_per_strategy=40)
    vec, _ = C.replay(paths, ms.CALIBRATED, sale_accounting="slice")
    for i in range(len(paths.strategy)):
        one, _ = C.trade_return(paths.price[i], paths.liquidity[i], paths.network[i], C.REFERENCE_SIZE, ms.CALIBRATED,
                                sale_accounting="slice")
        assert (np.isnan(one) and np.isnan(vec[i])) or one == pytest.approx(vec[i], abs=1e-9)


def test_the_default_accounting_is_unchanged_and_the_slice_of_the_whole_lot_is_the_net_ratio():
    paths = C.generate(12, paths_per_strategy=30)
    a, ra = C.replay(paths, ms.CALIBRATED)
    b, rb = C.replay(paths, ms.CALIBRATED, sale_accounting="position")
    assert np.array_equal(np.nan_to_num(a, nan=-9), np.nan_to_num(b, nan=-9)) and np.array_equal(ra, rb)
    mid, liq, net = np.array([3.0]), np.array([50_000.0]), np.array([0.01])
    assert C.slice_value(mid, liq, net, 1.0, 1.5)[0] == pytest.approx(C.net_ratio(mid, liq, net, np.array([1.5]))[0])
    assert C.slice_value(mid, liq, net, 0.2, 1.5)[0] < 0.2 * C.net_ratio(mid, liq, net, np.array([1.5]))[0]


def test_the_slice_accounting_is_refused_outside_the_causal_contract():
    with pytest.raises(ValueError):
        C.trade_return(PRICE, np.full(8, 5e4), np.full(8, 0.002), 1.5, ms.CALIBRATED, execution="immediate", sale_accounting="slice")
    with pytest.raises(ValueError):
        C.replay(C.generate(13, paths_per_strategy=5), ms.CALIBRATED, sale_accounting="autre")


COLLAPSE = np.array([1.0, 1.0, 1.40, 0.10, 0.30, 0.30, 0.30])  # tranche décidée à t = 2, effondrement à t = 3


@pytest.mark.parametrize("network,expected", [(C.NETWORK_USD, -0.74968), (20 * C.NETWORK_USD, -0.74216)])
def test_an_unsellable_slice_gives_way_to_the_stop_of_the_lot_like_the_simulator(network, expected):
    """Réserve de la revue sur 6d374b5 : avec un réseau × 20, la tranche de 20 % ne vaut rien à t = 3 alors que le lot
    restant touche le stop ; le simulateur (#206) la remplace par un stop du lot entier, exécuté à t = 4."""
    liq, net = np.full(len(COLLAPSE), 50_000.0), np.full(len(COLLAPSE), network)
    sim = _simulator(COLLAPSE, liq, net, 1.5, ms.CALIBRATED)
    one, events = C.trade_return(COLLAPSE, liq, net, 1.5, ms.CALIBRATED, sale_accounting="slice")
    vec, _ = C.replay(_one(COLLAPSE, liq, net), ms.CALIBRATED, 1.5, sale_accounting="slice")
    assert sim == pytest.approx(expected, abs=1e-5) and one == pytest.approx(sim, abs=1e-12) and vec[0] == pytest.approx(sim, abs=1e-12)
    if network > C.NETWORK_USD:
        assert [(e[0], e[1]) for e in events] == [(4, "stop_loss")]  # une seule vente, le lot entier
        legacy, old = C.trade_return(COLLAPSE, liq, net, 1.5, ms.CALIBRATED)
        assert [(e[0], e[1]) for e in old] == [(3, "take_profit"), (4, "stop_loss")]  # comptabilité historique inchangée
        assert legacy == pytest.approx(-0.78010, abs=1e-5)


def test_lot_paths_value_the_remaining_lot_as_one_sale_under_the_slice_accounting():
    """Réserve de la revue (LotPaths) : realized + remaining × ratio doit valoir la vente du reliquat."""
    liq, net = np.full(len(PRICE), 50_000.0), np.full(len(PRICE), 20 * C.NETWORK_USD)
    paths = _one(PRICE, liq, net)
    out, _, _, lots = C.lot_paths(paths, ms.CALIBRATED, 1.5, sale_accounting="slice")
    M, L, N = C.mids(paths, 1.5)[:3]
    partial = 0
    for t in range(2, len(PRICE)):
        rem = lots.remaining[0, t]
        if rem > 0:
            sale = float(C.slice_value(M[0, t], L[0, t], N[0, t], rem, 1.5))
            assert lots.realized[0, t] + rem * lots.ratio[0, t] == pytest.approx(lots.realized[0, t] + sale, abs=1e-12)
            partial += rem < 1
    assert partial and out[0] == pytest.approx(C.trade_return(PRICE, liq, net, 1.5, ms.CALIBRATED, sale_accounting="slice")[0], abs=1e-12)
    _, _, _, legacy = C.lot_paths(paths, ms.CALIBRATED, 1.5)
    assert np.array_equal(np.nan_to_num(legacy.ratio, nan=-9), np.nan_to_num(C.ratios(paths, 1.5), nan=-9))  # défaut inchangé


def test_the_reviewers_unsellable_slice_witness_matches_the_session():
    """Revue de GPT Work sur 6d374b5 : à t3 la tranche de 20 % ne rapporte rien, le lot entier vaut 3,822955391 USD et
    touche son stop ; la session remplace la tranche par un stop rempli à t4 : 3,758364313 USD (et non 23,72 USD)."""
    price, net = np.array([1, 1, 2, .5, .4, 3, 3.]), np.array([.1, .1, .1, 1, .1, .1, .1])
    liq = np.full(len(price), 1e6)
    sim = _simulator(price, liq, net, 10.0, ms.CALIBRATED)
    one, events = C.trade_return(price, liq, net, 10.0, ms.CALIBRATED, sale_accounting="slice")
    vec, _ = C.replay(_one(price, liq, net), ms.CALIBRATED, 10.0, sale_accounting="slice")
    assert (1 + sim) * 10 == pytest.approx(3.758364313, abs=1e-9)
    assert (1 + one) * 10 == pytest.approx(3.758364313, abs=1e-9) and (1 + vec[0]) * 10 == pytest.approx(3.758364313, abs=1e-9)
    assert [(e[0], e[1]) for e in events] == [(4, "stop_loss")]


def test_slice_events_report_what_the_sold_quantity_realized():
    """Revue : les événements scalaires notaient le ratio de la position entière comme ratio d'exécution."""
    liq, net = np.full(len(PRICE), 50_000.0), np.full(len(PRICE), 20 * C.NETWORK_USD)
    _, events = C.trade_return(PRICE, liq, net, 1.5, ms.CALIBRATED, sale_accounting="slice")
    mid = C.mids(_one(PRICE, liq, net), 1.5)[0][0]
    remaining = 1.0
    for t, _why, share, ratio, *_ in events:
        sold = remaining * share
        assert ratio == pytest.approx(float(C.slice_value(mid[t], liq[t], net[t], sold, 1.5)) / sold, abs=1e-4)
        remaining -= sold
    _, legacy = C.trade_return(PRICE, liq, net, 1.5, ms.CALIBRATED)
    assert [round(e[3], 4) for e in legacy] == [round(float(C.net_ratio(np.array([mid[e[0]]]), np.array([liq[e[0]]]),
                                                                       np.array([net[e[0]]]), np.array([1.5]))[0]), 4) for e in legacy]


def test_the_calibrator_portfolio_carries_the_slice_contract_explicitly():
    """Revue : le portefeuille à lots simultanés ne propageait pas « slice » ; le contrat corrigé est une option explicite."""
    paths = C.generate(12, paths_per_strategy=20)
    default = C.MemecoinCalibrator()
    assert default.sale_accounting == "position"
    a, b = default._replayed(paths, ms.CALIBRATED), C.MemecoinCalibrator(sale_accounting="slice")._replayed(paths, ms.CALIBRATED)
    ref = C.lot_paths(paths, ms.CALIBRATED, sale_accounting="slice")
    assert np.array_equal(np.nan_to_num(b[0], nan=-9), np.nan_to_num(ref[0], nan=-9))
    assert np.array_equal(np.nan_to_num(a[0], nan=-9), np.nan_to_num(C.lot_paths(paths, ms.CALIBRATED)[0], nan=-9))
    with pytest.raises(ValueError):
        C.MemecoinCalibrator(execution="immediate", arrival_gap=None, sale_accounting="slice")
