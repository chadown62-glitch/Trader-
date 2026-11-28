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
    décision prise sur le lot restant (marque / coût restant), comme la session."""
    mid1 = float(C.entry(np.array([size]), np.array([liq[1]]), np.array([net[1]]))[0])
    qty, basis, cash, pos, pending = mid1 / price[1], size, 0.0, {"high": 1.0, "stage": 0}, None
    for t in range(2, len(price)):
        point = {"price": price[t], "liquidity_usd": liq[t]}
        if pending is not None:
            why, share = pending
            sold = qty * share
            cash += SIM.value(sold, point, net[t])[0]
            basis -= basis * share
            qty -= sold
            pending = None
            pos["stage"] += why == "take_profit"
            if share >= 1.0:
                qty = 0.0
                break
        d = ms.exit_decision(pos, SIM.value(qty, point, net[t])[0] / basis, policy)
        pending = d if d is not None else None
    if qty > 0:
        cash += SIM.value(qty, {"price": price[-1], "liquidity_usd": liq[-1]}, net[-1])[0]
    return cash / size - 1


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
