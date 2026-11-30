import json

import numpy as np
import pandas as pd
import pytest

from sentinelle.config import timeframe_ms
from sentinelle.scalp.c040 import HORIZONS, observe
from sentinelle.market.hub import MarketHub

MINUTE = timeframe_ms("1m")
START = int(pd.Timestamp("2026-01-05", tz="UTC").timestamp()*1000)  # Monday


def bars(count, step=MINUTE, start=START, slope=.001):
    p = 100 + np.arange(count) * slope
    return pd.DataFrame(dict(t=start + np.arange(count)*step, o=p, h=p+.01, l=p-.01,
                             c=p, v=10., taker_buy=6.))


def test_all_horizons_utc_week_closure_and_reproducibility():
    count = 9*7*1440
    source = bars(count+3)
    end = START + count*MINUTE
    view = observe("A", {"1m": source}, end)
    assert list(view["horizons"]) == list(HORIZONS)
    for h in view["horizons"].values():
        assert h["status"] == "ready" and h["close_ms"] == end
        assert h["buy_share"] == .6 and h["sell_share"] == .4
        assert h["trend"] == "up" and h["relative_volume"] == 1
    before = observe("A", {"1m": source}, end-1)["horizons"]["1w"]
    assert before["close_ms"] == end-timeframe_ms("1w") and before["status"] == "insufficient_history"
    source.loc[source.t >= end, "h"] = 1e6
    replay = observe("A", {"1m": source.sample(frac=1, random_state=7)}, end)
    assert json.dumps(view, allow_nan=False) == json.dumps(replay, allow_nan=False)


def test_closed_bar_features_and_late_arrival():
    frame = bars(51)
    end = START+50*MINUTE
    frame["available_ms"] = frame.t + MINUTE
    frame.loc[49, "available_ms"] += 1000
    frame.loc[49, ["h", "c"]] = [220., 219.]
    v = observe("A", {"1m": frame}, end)["horizons"]["5m"]
    assert v["status"] == "incomplete" and v["valid_source_bars"] == 4
    v = observe("A", {"1m": frame}, end+1000, bar_close_ms=end)["horizons"]["5m"]
    assert v["breakout"] == "up" and v["resistance"] < 101 and v["close_ms"] == end


@pytest.mark.parametrize("defect", ["hole", "duplicate", "misaligned", "bad_ohlc"])
def test_no_invented_quote(defect):
    frame = bars(50)
    if defect == "hole":
        frame = frame.drop(47)
    elif defect == "duplicate":
        frame = pd.concat([frame, frame.iloc[[47]]])
    elif defect == "misaligned":
        frame.loc[47, "t"] += 5
    else:
        frame.loc[47, "l"] = 500
    view = observe("A", {"1m": frame}, START+50*MINUTE)
    assert view["horizons"]["5m"]["status"] == "incomplete"
    assert view["horizons"]["1m"]["status"] == "insufficient_history"


def test_listing_stale_and_unavailable_pressure():
    frame = bars(10).drop(columns="taker_buy")
    v = observe("NEW", {"1m": frame}, START+10*MINUTE)
    assert v["horizons"]["1m"]["buy_share"] is None
    assert v["horizons"]["1w"]["status"] != "ready"
    assert "insufficient_data" in v["summary"]["states"]
    stale = observe("NEW", {"1m": frame}, START+30*MINUTE)
    assert stale["horizons"]["1m"]["status"] == "stale"


def test_slow_up_short_correction_and_no_upsampling():
    end = START + 12*timeframe_ms("1d")
    daily = bars(12, timeframe_ms("1d"))
    fast = bars(150, start=end-150*MINUTE, slope=-.02)
    v = observe("A", {"1d": daily, "1m": fast}, end)
    assert {"general_up", "local_correction", "contradiction"} <= set(v["summary"]["states"])
    assert not v["summary"]["financial_use"] and v["summary"]["contradictions"]["down"]
    assert observe("A", {"1d": daily}, end)["horizons"]["5m"]["status"] == "unavailable"


def test_flat_market_and_potential_reversal():
    frame = bars(11, slope=0)
    end = START+11*MINUTE
    assert "consolidation" in observe("A", {"1m": frame}, end)["summary"]["states"]
    frame.loc[10, "h"] = 105
    assert "potential_reversal" in observe("A", {"1m": frame}, end)["summary"]["states"]


def test_existing_poll_retains_only_closed_original_receipt():
    from unittest.mock import Mock
    source = Mock()
    source.name = "fixture"
    source.now_ms.return_value = START + MINUTE + 20
    source.fetch_ohlcv.return_value = [[START, 10, 12, 9, 10, 2], [START+MINUTE, 12, 13, 11, 12, 3]]
    hub = MarketHub(source, None)
    for _ in range(2):
        hub._poll_symbol("A")
    minute = hub.vision_sources("A")["1m"]
    assert list(minute.ts) == [START] and list(minute.available_ms) == [START+MINUTE+20]
    assert not hub.vision_sources("B")
    assert source.fetch_ohlcv.call_count == 2


def test_native_receipt_precedes_cleanup_and_survives_missing_volume():
    from unittest.mock import Mock
    source = Mock()
    source.name = "fixture"
    end = START + 10 * timeframe_ms("1h")
    source.now_ms.return_value = end + 5000
    rows = bars(10, timeframe_ms("1h"))[["t", "o", "h", "l", "c", "v"]].values.tolist()
    rows[-1][-1] = None
    source.fetch_ohlcv.return_value = rows
    hub = MarketHub(source, None)
    hub._tracked["1h"] = {"A"}
    hub._check_closes()
    sources = hub.vision_sources("A")
    assert observe("A", sources, end)["horizons"]["1h"]["status"] != "ready"
    view = observe("A", sources, end+5000)["horizons"]["1h"]
    assert view["status"] == "ready" and view["relative_volume"] is None
    hub.untrack("A", "1h")
    assert not hub.vision_sources("A")


@pytest.mark.parametrize("attached", [False, True])
@pytest.mark.parametrize("veto", [False, True])
def test_real_stage_path_preserves_fill_and_risk(db, paper, pm, prices, clock, attached, veto):
    from copy import deepcopy
    from sentinelle.agent.agent import TradingAgent
    from sentinelle.config import DEFAULT_SETTINGS
    from sentinelle.risk.manager import RiskManager
    from tests.test_risk_agent_backtest import _feat_with_signal

    settings = deepcopy(DEFAULT_SETTINGS)
    settings["ai"].update(regime_filter=False, strategies={"trend_breakout": True})
    settings["risk"]["min_reward_to_fees"] = 1.
    risk = RiskManager(db, paper.account_id, lambda: settings, clock)
    if veto:
        risk.halt("C040 deterministic veto")
    _, features, indices = _feat_with_signal()
    features = features.iloc[:indices[-1]+1]
    prices["ETH/USDC"] = float(features.close.iloc[-1])
    end = int(features.ts.iloc[-1])+timeframe_ms("1h")
    minutes = bars(150, start=end-150*MINUTE)
    agent = TradingAgent("ia_entrainement", "training", db, pm, risk, lambda: settings, lambda: None,
                         timeframe="1h", clock=lambda: end/1000,
                         vision_sources=(lambda symbol: {"1m": minutes}) if attached else None)
    agent.running = True
    agent.on_bar("ETH/USDC", features)
    stages = [json.loads(r["data"]) for r in db.query("SELECT data FROM decisions WHERE kind='specialist' ORDER BY id")]
    assert [s["verdict"] for s in stages] == ["pass", "pass", "veto" if veto else "pass", "skipped" if veto else "pass"]
    assert [s["stage"] for s in stages if "c040" in s] == (["regime", "alpha"] if attached else [])
    assert db.scalar("SELECT COUNT(*) FROM fills") == (0 if veto else 1)


@pytest.mark.parametrize("scale", [1, 2])
def test_paired_paper_week_on_thirty_euros(scale):
    """A fixed synthetic path, common fills, equity and fees; no tuning or financial inference."""
    from copy import deepcopy
    from sentinelle.agent.agent import TradingAgent
    from sentinelle.config import DEFAULT_SETTINGS
    from sentinelle.execution.paper import PaperBroker
    from sentinelle.execution.positions import PositionManager
    from sentinelle.market.markets import MarketInfo
    from sentinelle.risk.manager import RiskManager
    from sentinelle.storage.db import Database
    from tests.conftest import FakeClock, Prices
    from tests.test_risk_agent_backtest import _feat_with_signal

    _, features, indices = _feat_with_signal()
    first = indices[0]
    assert first + 168 <= len(features)
    symbol = "ETH/EUR"
    market = MarketInfo(symbol, "ETH", "EUR", .0001, .01, .0001, 5.)
    settings = deepcopy(DEFAULT_SETTINGS)
    settings["ai"].update(regime_filter=False, strategies={"trend_breakout": True})
    settings["risk"]["min_reward_to_fees"] = 1.
    settings["paper"].update(fee_rate=.001*scale, slippage_bps=5*scale)
    signals = set(indices)

    def replay(attached):
        db = Database(":memory:")
        try:
            clock, prices = FakeClock(), Prices()
            aid = db.insert("accounts", dict(name="fixture", kind="paper", role="manual", quote="EUR",
                                             initial_balance=30., created_at=clock()))
            broker = PaperBroker(db, aid, "EUR", lambda _: market, prices, fee_rate=.001*scale,
                                 slippage_bps=5*scale, clock=clock)
            broker.set_balance("EUR", 30.)
            risk = RiskManager(db, aid, lambda: settings, clock)
            agent = TradingAgent("ia_entrainement", "training", db, PositionManager(db, broker, clock=clock),
                                 risk, lambda: settings, lambda: None, timeframe="1h", clock=clock,
                                 vision_sources=(lambda _: {"1h": features}) if attached else None)
            agent.running = True
            equity = [30.]
            for i in range(first, first+168):
                row = features.iloc[i]
                start = int(row.ts)
                end = start + timeframe_ms("1h")
                clock.t = end / 1000
                prices[symbol] = float(row.close)
                broker.process_bar(symbol, row.open, row.high, row.low, row.close, start, end)
                agent.on_bar(symbol, features.iloc[:i+1], sig_at={"trend_breakout": i in signals})
                equity.append(broker.equity()[0])
            fills = [dict(r) for r in db.query("SELECT f.side, f.amount, f.price, f.fee, f.ts, o.type FROM fills f JOIN orders o ON o.id=f.order_id ORDER BY f.id")]
            realized = [r["realized_pnl"] for r in db.query("SELECT realized_pnl FROM positions WHERE status='closed' ORDER BY id")]
            return equity, fills, realized
        finally:
            db.close()

    plain = replay(False)
    assert replay(True) == plain
    equity, fills, realized = plain
    slip = .0005*scale
    slip_eur = sum(f["amount"] * f["price"] * slip / (1 + slip if f["side"] == "buy" else 1 - slip)
                   for f in fills if f["type"] in ("market", "stop"))
    assert len(realized) == 4 and len(fills) == 8
    print(dict(scale=scale, slippage_eur=slip_eur, final=equity[-1], drawdown=max(1-equity/np.maximum.accumulate(equity)),
               fees=sum(r["fee"] for r in fills), fills=len(fills), closed=len(realized),
               realized_eur=realized))
