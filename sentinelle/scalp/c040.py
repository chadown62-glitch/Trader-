"""Read-only multi-timeframe observations. Times are UTC milliseconds, labelled by open."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import timeframe_ms

HORIZONS = ("1m", "5m", "15m", "1h", "4h", "1d", "1w")
HISTORY = 8  # preceding completed candles, separate from the candle under observation
MONDAY = 4 * timeframe_ms("1d")  # 1970-01-05
ALIASES = dict(ts="t", open="o", high="h", low="l", close="c", volume="v")


def _prepare(frame, step, cutoff, observed):
    frame = frame.rename(columns=ALIASES)
    t = frame["t"]
    # Reject ambiguous duplicates within the available prefix; never choose by row order.
    mask = (t >= cutoff - (HISTORY + 2) * timeframe_ms("1w")) & (t + step <= cutoff)
    if "available_ms" in frame:
        mask &= frame.available_ms.between(t + step, observed)
    d = frame.loc[mask, [k for k in ("t", "o", "h", "l", "c", "v", "taker_buy") if k in frame]].copy()
    d = d.loc[~d.t.duplicated(keep=False)].set_index("t").sort_index()
    p = d[["o", "h", "l", "c"]]
    valid = (np.isfinite(p).all(axis=1) & (d.l > 0) & (d.l <= d.o) & (d.l <= d.c)
             & (d.h >= d.o) & (d.h >= d.c))
    d = d.loc[valid].copy()
    d["v"] = d.get("v", np.nan)
    d["v"] = d.v.where(np.isfinite(d.v) & (d.v >= 0))
    d["taker_buy"] = d.get("taker_buy", np.nan)
    d["taker_buy"] = d.taker_buy.where(d.taker_buy.between(0, d.v))
    return d


def _view(data, native, horizon, cutoff, observed):
    width, step = timeframe_ms(horizon), timeframe_ms(native)
    origin = MONDAY if horizon == "1w" else 0
    end = (cutoff - origin) // width * width + origin
    count = width // step
    start = end - (HISTORY + 1) * width
    d = data.loc[start:end - 1]
    d = d.loc[(d.index - origin) % step == 0]
    groups = d.groupby((d.index - start) // width)
    n = groups.size().reindex(range(HISTORY + 1), fill_value=0)
    current = int(n.iloc[-1])
    contiguous = 0
    for size in reversed(n):
        if size != count:
            break
        contiguous += 1
    last = int(data.index[-1]) + step if len(data) else None
    result = dict(source=native, expected_close_ms=end, close_ms=end if current == count else None, age_ms=observed-end,
                  source_last_close_ms=last, valid_source_bars=current,
                  expected_source_bars=count, consecutive_closed_bars=contiguous)
    if observed - end >= width or (last is not None and last < end - width):
        return dict(result, status="stale")
    if current != count:
        return dict(result, status="incomplete" if current else "unavailable")
    current_rows = d.loc[end-width:end-1]
    result["bar"] = dict(open=float(current_rows.o.iloc[0]), high=float(current_rows.h.max()),
                         low=float(current_rows.l.min()), close=float(current_rows.c.iloc[-1]))
    if contiguous < HISTORY + 1:
        return dict(result, status="insufficient_history")
    c = groups.c.last().to_numpy()
    h, l = groups.h.max().to_numpy(), groups.l.min().to_numpy()
    returns = np.diff(np.log(c))
    momentum = float(c[-1] / c[0] - 1)
    vol = float(np.std(returns, ddof=1))
    direction = "up" if momentum > vol else "down" if momentum < -vol else "flat"
    resistance, support = float(max(h[:-1])), float(min(l[:-1]))
    breakout = "up" if c[-1] > resistance else "down" if c[-1] < support else None
    reversal = ("down" if h[-1] > resistance and c[-1] < resistance else
                "up" if l[-1] < support and c[-1] > support else None)
    higher = h[-1] > h[-2] and l[-1] > l[-2]
    lower = h[-1] < h[-2] and l[-1] < l[-2]
    volume = groups.v.sum(min_count=count).to_numpy()
    buy = groups.taker_buy.sum(min_count=count).iloc[-1]
    typical = np.median(volume[:-1])
    relative = float(volume[-1]/typical) if typical > 0 and np.isfinite(volume[-1]) else None
    share = float(buy/volume[-1]) if volume[-1] > 0 and np.isfinite(buy) else None
    return dict(result, status="ready", trend=direction, momentum=momentum,
                volatility=vol, relative_volume=relative, support=support, resistance=resistance,
                structure="higher_high_low" if higher else "lower_high_low" if lower else "mixed",
                breakout=breakout, potential_reversal=reversal, buy_share=share,
                sell_share=None if share is None else 1-share,
                accelerating=bool(abs(returns[-1]) > abs(returns[-2]) and returns[-1]*momentum > 0))


def _summary(views):
    ready = {k: v for k, v in views.items() if v["status"] == "ready"}
    missing = {k: v["status"] for k, v in views.items() if k not in ready}
    up = [k for k, v in ready.items() if v["trend"] == "up"]
    down = [k for k, v in ready.items() if v["trend"] == "down"]
    slow = next((ready[k]["trend"] for k in ("1w", "1d", "4h") if k in ready), None)
    fast = next((ready[k] for k in ("15m", "5m", "1m") if k in ready), None)
    states = []
    if slow in ("up", "down"):
        states.append("general_" + slow)
    if fast and slow in ("up", "down") and fast["trend"] not in (slow, "flat"):
        states.append("local_correction" if slow == "up" else "local_rebound")
    if fast and fast["accelerating"]:
        states.append("acceleration")
    if ready and all(v["trend"] == "flat" for v in ready.values()):
        states.append("consolidation")
    if any(v["potential_reversal"] for v in ready.values()):
        states.append("potential_reversal")
    contradictions = {"up": up, "down": down} if up and down else {}
    if contradictions:
        states.append("contradiction")
    reasons = []
    if len(ready) < 2:
        states.append("insufficient_data")
        reasons.append("fewer_than_two_ready_horizons")
    if not slow:
        reasons.append("no_long_horizon_context")
    return dict(states=states, contradictions=contradictions, unavailable=missing,
                abstention_reasons=reasons, financial_use=False)


def observe(symbol, sources, as_of_ms, *, bar_close_ms=None):
    """sources maps native timeframe to single-asset OHLCV frames (archive or hub names).
    available_ms is optional for immutable archives (availability assumed at close).
    Never upsample. Use a complete native series per horizon, without splicing sources.
    """
    observed = int(as_of_ms)
    cutoff = min(observed, int(bar_close_ms)) if bar_close_ms is not None else observed
    prepared = {k: _prepare(v, timeframe_ms(k), cutoff, observed)
                for k, v in sources.items() if k in HORIZONS and not v.empty}
    views = {}
    for h in HORIZONS:
        candidates = []
        for k in reversed(HORIZONS):
            if k not in prepared or timeframe_ms(h) % timeframe_ms(k):
                continue
            view = _view(prepared[k], k, h, cutoff, observed)
            candidates.append(view)
            if view["status"] == "ready":
                break
        views[h] = max(candidates, key=lambda v: (v["status"] == "ready", v["consecutive_closed_bars"],
                                                  v["valid_source_bars"]/v["expected_source_bars"]),
                       default={"status": "unavailable", "source": None})
    return dict(capability="C040", symbol=symbol, as_of_ms=observed, cutoff_ms=cutoff,
                horizons=views, summary=_summary(views))
