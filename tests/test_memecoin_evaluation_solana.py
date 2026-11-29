"""Synthetic accounting proofs. No historical quotes or strategy profitability are implied."""
from decimal import Decimal as D

import pytest

from tools.evaluation import memecoin as m


def fixture():
    # 10 units bought for 10 EUR, then two sales of 2 and 8. Charge 10 cents per transaction.
    dates = [f"2026-11-{i:02d}T12:00:00Z" for i in (1, 2, 3, 8)]
    key = "momentum/M"
    market = dict(version=1, evidence="synthetic", chain="solana", source_ref="unit-test",
                  max_age_seconds=120, settings={"reserve_fraction": ".25"}, universe=["M"], frames=[])
    trace = dict(version=1, market_sha256="fixture", producer="test", protocol_id="test-fees",
                 strategies=list(m.NAMES), cost_scale=1, steps=[])
    for i, (date, held, amount, price, side) in enumerate(zip(
            dates, [0, 0, 10, 8], [0, 10, 2, 8], [1, 1, 2, 2], ["", "buy", "sell", "sell"])):
        def quote(q):
            return dict(quantity=q, mid_value_eur=q*price, costs_eur={k: ".1" if k == "network" else 0 for k in m.COSTS},
                        received_at=date, ref="fixture", status="quoted")
        def marks(q):
            return {key: [quote(q)]} if q else {}
        after = held + (amount if side == "buy" else -amount)
        market["frames"].append(dict(time=date, marks=marks(held), executions={"q": dict(quote(amount), side=side, asset="M")},
                                     post_marks={"q": marks(after)}))
        orders = [dict(side=side, strategy="momentum", quantity=amount, asset="M", quote_id="q",
                       decided_at=dates[i-1], used_at={"signal": dates[i-1]})] if i else []
        trace["steps"].append(dict(time=date, orders=orders))
    return market, trace


def test_shared_cash_partial_sales_stress_and_paired_removal():
    market, full = fixture()
    without = dict(full, strategies=[s for s in m.NAMES if s != "momentum"],
                   steps=[dict(time=s["time"], orders=[]) for s in full["steps"]])
    traces = [dict(s, cost_scale=k) for s in (full, without) for k in (1, 2)]
    out = m.compare(market, "fixture", traces)
    for k in (1, 2):
        runs = out["runs"][str(k)]
        r = runs["portfolio"]
        cost = D(".3") * k
        assert r["final_eur"] == 40 - cost and r["costs_paid_eur"]["network"] == cost
        assert r["locked_lot_hours"] == 144 and r["net_geometric_week"] == (40-cost)/30-1
        assert runs["marginal_eur"]["momentum"] == 10-cost
        assert runs["marginal_eur"]["sniper"] is None


def test_confirmed_unsellable_vs_missing_and_exits_after_drawdown():
    market, trace = fixture()
    trace["steps"][2]["orders"] = []  # held through an observed outage
    market["frames"][2]["marks"]["momentum/M"][0]["status"] = "no_route"
    last = market["frames"][-1]
    mark = last["marks"]["momentum/M"][0]
    mark.update(quantity=10, mid_value_eur=5)
    last["executions"]["q"].update(quantity=10, mid_value_eur=5)
    trace["steps"][-1]["orders"][0]["quantity"] = 10
    r = m.audit(market, trace, "fixture")
    assert r["ever_unsellable_lots"] == 1 and r["unsellable_lot_hours"] == 120
    assert r["max_drawdown"] > D(".1") and r["fills"] == 2 and r["open_units"] == {}
    del market["frames"][2]["marks"]["momentum/M"]
    assert m.compare(market, "fixture", [trace])["runs"]["1"]["portfolio"]["status"] == "indeterminate"


@pytest.mark.parametrize("problem", ["stale", "future", "unknown_fee", "size", "protocol", "decision", "duplicate"])
def test_refuses_unsupported_evidence(problem):
    market, trace = fixture()
    q = market["frames"][1]["executions"]["q"]
    if problem == "stale":
        q["received_at"] = market["frames"][0]["time"]
    elif problem == "future":
        q["received_at"] = market["frames"][2]["time"]
    elif problem == "unknown_fee":
        del q["costs_eur"]["network"]
    elif problem == "size":
        q["quantity"] = 20
    elif problem == "protocol":
        trace["market_sha256"] = "different"
    elif problem == "decision":
        trace["steps"][1]["orders"][0]["decided_at"] = market["frames"][1]["time"]
    else:
        trace["steps"][1]["orders"] *= 2
    with pytest.raises((KeyError, ValueError, m.EvidenceGap)):
        m.audit(market, trace, "fixture")


def test_reserve_includes_buy_costs_and_is_declared_before_the_replay():
    market, trace = fixture()
    market["settings"]["reserve_fraction"] = "0.665"  # 19.95 EUR required, only 19.90 after the buy
    with pytest.raises(ValueError, match="Réserve"):
        m.audit(market, trace, "fixture")
    del market["settings"]["reserve_fraction"]
    assert m.compare(market, "fixture", [trace])["runs"]["1"]["portfolio"]["status"] == "indeterminate"


@pytest.mark.parametrize("second_id", ["q", "alias"])
def test_consumed_receipt_cannot_fund_two_strategies_across_frames(second_id):
    from copy import deepcopy

    market, trace = fixture()
    first = market["frames"][1]
    second = deepcopy(first)
    second["time"] = "2026-11-02T12:00:30Z"
    marks = first["post_marks"]["q"]
    second["marks"] = deepcopy(marks)
    second["post_marks"] = {second_id: {**marks, "sniper/M": marks["momentum/M"]}}
    second["executions"] = {second_id: first["executions"]["q"]}
    order = dict(trace["steps"][1]["orders"][0], strategy="sniper", quote_id=second_id)
    market["frames"][2:] = [second]
    trace["steps"][2:] = [dict(time=second["time"], orders=[order])]
    with pytest.raises(ValueError, match="Reçu de devis déjà exécuté"):
        m.audit(market, trace, "fixture")
