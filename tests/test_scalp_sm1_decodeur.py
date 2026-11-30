"""SM1 : témoins chiffrés du décodeur multi-segments, codés avant toute requête Dune (section 3.2 de
docs/scalp/smart-money-2026-11-29.md), choix du témoin et coûts à la taille négociée. Aucune donnée, aucun réseau."""

import pytest

from sentinelle.scalp import sm1_decodeur as D

TOKEN, INTER, OTHER = "Tok1111111111111111111111111111111111111111", "Mid2222222222222222222222222222222222222222", \
    "Oth3333333333333333333333333333333333333333"


def seg(tx, sold, q, bought, a, usd=None, *, trader="W1", t=1_000.0, usd_sold=None, usd_bought=None, fee=None):
    row = {"tx_id": tx, "trader_id": trader, "block_time": t, "token_sold_mint_address": sold, "token_sold_amount": q,
           "token_bought_mint_address": bought, "token_bought_amount": a, "amount_usd": usd}
    if usd_sold is not None:
        row["amount_usd_sold"] = usd_sold
    if usd_bought is not None:
        row["amount_usd_bought"] = usd_bought
    if fee is not None:
        row["fee_usd"] = fee
    return row


def test_witness_1_a_usdc_wsol_token_route_spends_100_usd_not_200():
    rows = [seg("tx1", D.USDC, 100.0, D.WSOL, 0.5, 100.0), seg("tx1", D.WSOL, 0.5, TOKEN, 1000.0, 100.0)]
    naive = sum(r["amount_usd"] for r in rows if r["token_sold_mint_address"] in D.QUOTES)
    trades, report = D.decode(rows)
    assert naive == 200.0 and len(trades) == 1
    t = trades[0]
    assert (t.side, t.mint, t.quantity, t.usd) == ("achat", TOKEN, 1000.0, pytest.approx(100.0))


def test_witness_2_a_three_segment_route_with_fees_spends_100_usd_and_reconciles_0_6_usd():
    rows = [seg("tx2", D.USDC, 100.0, D.WSOL, 0.4985, usd_sold=100.0, usd_bought=99.7, fee=0.3),
            seg("tx2", D.WSOL, 0.4985, INTER, 9955.0, usd_sold=99.7, usd_bought=99.55, fee=0.15),
            seg("tx2", INTER, 9955.0, TOKEN, 994.0, usd_sold=99.55, usd_bought=99.4, fee=0.15)]
    trades, report = D.decode(rows)
    t = trades[0]
    assert t.usd == pytest.approx(100.0) and t.fees_declared == pytest.approx(0.6) and t.fee_gap == pytest.approx(0.0, abs=1e-9)
    short = [dict(r, fee_usd=0.1) for r in rows]  # 0,3 USD déclarés pour 0,6 USD d'écart : non rapprochés
    trades, report = D.decode(short)
    assert not trades and report["exclusions"]["frais_non_rapproches"] == 1 and report["transactions_exclues"]["frais_non_rapproches"] == [["tx2", "W1"]]


def test_a_sale_through_wsol_to_usdc_is_valued_on_the_usdc_received():
    rows = [seg("tx3", TOKEN, 500.0, D.WSOL, 0.25, 50.0), seg("tx3", D.WSOL, 0.25, D.USDC, 49.9, usd_sold=50.0, usd_bought=49.9)]
    t = D.decode(rows)[0][0]
    assert (t.side, t.quantity, t.usd) == ("vente", 500.0, pytest.approx(49.9))


def test_a_split_route_prices_each_mint_at_its_weighted_average():
    rows = [seg("tx4", D.USDC, 60.0, TOKEN, 600.0, 60.0), seg("tx4", D.USDC, 40.0, TOKEN, 380.0, 40.0)]
    t = D.decode(rows)[0][0]
    assert t.usd == pytest.approx(100.0) and t.quantity == pytest.approx(980.0)


def test_excluded_transactions_are_counted_by_reason():
    rows = [
        seg("rt", D.WSOL, 1.0, TOKEN, 1000.0, 200.0), seg("rt", TOKEN, 1000.0, D.WSOL, 0.99, 198.0),  # aller-retour interne
        seg("part", D.WSOL, 1.0, TOKEN, 1000.0, 200.0), seg("part", TOKEN, 400.0, D.WSOL, 0.4, 80.0),  # achat puis revente
        seg("two", TOKEN, 100.0, OTHER, 50.0, 20.0),                                                    # jeton contre jeton
        seg("quote", D.USDC, 100.0, D.WSOL, 0.5, 100.0),                                                # cotation seule
        seg("nop", D.USDC, 100.0, TOKEN, 1000.0, None),                                                 # sans prix
    ]
    trades, report = D.decode(rows)
    ex = report["exclusions"]
    assert not trades
    assert ex["aller_retour_interne"] == 2 and ex["plusieurs_jetons"] == 1 and ex["sans_jeton"] == 1 and ex["prix_absent"] == 1


def test_segments_are_grouped_by_transaction_and_signer():
    rows = [seg("tx5", D.USDC, 100.0, TOKEN, 1000.0, 100.0, trader="A"), seg("tx5", D.USDC, 50.0, TOKEN, 500.0, 50.0, trader="B")]
    trades, _ = D.decode(rows)
    assert sorted((t.trader_id, t.usd) for t in trades) == [("A", 100.0), ("B", 50.0)]


def _buy(tx, trader, t, usd, mint=TOKEN):
    return D.Trade(tx, trader, t, "achat", mint, 1.0, usd, None, None)


def test_the_witness_is_the_closest_unqualified_buy_with_frozen_tie_breaks():
    signal = _buy("s", "LEAD", 1_000.0, 300.0)
    cands = [_buy("a", "X", 1_300.0, 300.0), _buy("b", "Y", 800.0, 290.0), _buy("c", "Z", 1_200.0, 310.0),
             _buy("d", "Q", 1_000.0, 300.0), _buy("e", "X", 1_000.0, 40.0), _buy("f", "X", 1_700.0, 300.0),
             _buy("g", "X", 1_010.0, 300.0, mint=OTHER)]
    assert D.choose_witness(signal, cands, qualified={"Q"}).tx_id == "b"  # Q qualifié, e trop petit, f hors fenêtre
    tie = [_buy("z2", "X", 1_100.0, 320.0), _buy("z1", "Y", 900.0, 320.0), _buy("y", "W", 1_100.0, 330.0)]
    assert D.choose_witness(signal, tie, qualified=set()).tx_id == "z1"  # même écart de temps et de montant : plus petit tx_id
    assert D.choose_witness(signal, [_buy("h", "X", 1_601.0, 300.0)], qualified=set()) is None


def test_costs_at_the_traded_size_match_the_frozen_round_trip():
    assert D.round_trip_pct(12.0, 1.10) == pytest.approx(0.0263, abs=5e-5)
    assert D.round_trip_pct(12.0, 1.10, scale=2.0) == pytest.approx(2 * D.round_trip_pct(12.0, 1.10))
    assert D.swap_cost_usd(1_000.0) == pytest.approx(13.002)
