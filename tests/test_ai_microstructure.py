"""Données enrichies et caractéristiques de flux de l'IA : lecture complète des archives, agrégation, causalité, sens des
mesures, repli OHLCV, jonction aux candidats, challenger sans effet sur le modèle actuel (aucun réseau)."""

import io
import zipfile

import numpy as np
import pandas as pd
import pytest

from sentinelle.ai import microstructure as M
from sentinelle.ai.labeling import MODEL_COLUMNS
from sentinelle.ai.model import MetaModel

H4 = 4 * 3_600_000


def _minutes(n_bars=2, start=1_700_006_400_000, seed=0):
    rng = np.random.default_rng(seed)
    n = n_bars * 240
    t = start + 60_000 * np.arange(n)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.001, n)))
    o = np.r_[100.0, c[:-1]]
    v = rng.uniform(1, 2, n)
    tb = v * rng.uniform(0.3, 0.7, n)
    return pd.DataFrame({"t": t, "o": o, "h": np.maximum(o, c) * 1.0005, "l": np.minimum(o, c) * 0.9995, "c": c, "v": v,
                         "qv": v * c, "n": rng.integers(5, 50, n).astype(float), "tb": tb, "tbq": tb * c})


def test_the_full_archive_reader_keeps_dollar_volume_trades_and_buyer_volume(tmp_path):
    rows = [[1_700_000_000_000_000, 1, 2, 0.5, 1.5, 10, 1_700_000_059_999_999, 15, 7, 6, 9, 0]]
    buf = io.StringIO()
    pd.DataFrame(rows).to_csv(buf, header=False, index=False)
    path = tmp_path / "X-1m-2026-08.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("X-1m-2026-08.csv", buf.getvalue())
    d = M.read_month_full(path)
    assert list(d.columns) == M.MINUTE_COLUMNS
    assert d.loc[0, "t"] == 1_700_000_000_000 and d.loc[0, "qv"] == 15 and d.loc[0, "n"] == 7 and d.loc[0, "tbq"] == 9


def test_minutes_aggregate_into_enriched_bars_with_intrabar_measures():
    m = _minutes()
    bars = M.aggregate(m, "4h")
    assert len(bars) == 2 and (bars["minutes"] == 240).all()
    first = m.iloc[:240]
    assert bars.loc[0, "open"] == first["o"].iloc[0] and bars.loc[0, "close"] == first["c"].iloc[-1]
    assert bars.loc[0, "high"] == first["h"].max() and bars.loc[0, "volume"] == pytest.approx(first["v"].sum())
    assert bars.loc[0, "quote_volume"] == pytest.approx(first["qv"].sum()) and bars.loc[0, "trades"] == first["n"].sum()
    r = np.log(first["c"]).diff().to_numpy().copy()
    r[0] = np.log(first["c"].iloc[0] / first["o"].iloc[0])
    assert bars.loc[0, "rv"] == pytest.approx(np.sqrt((r ** 2).sum()))
    imb = (2 * first["tb"] - first["v"]) / first["v"]
    assert bars.loc[0, "imbalance_std"] == pytest.approx(imb.std())


def _bars(n=400, seed=1, extended=True):
    rng = np.random.default_rng(seed)
    ts = 1_600_000_000_000 // H4 * H4 + H4 * np.arange(n)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    o = np.r_[100.0, c[:-1]]
    v = rng.uniform(100, 200, n)
    df = pd.DataFrame({"ts": ts, "open": o, "high": np.maximum(o, c) * 1.01, "low": np.minimum(o, c) * 0.99, "close": c, "volume": v})
    if extended:
        tb = v * rng.uniform(0.3, 0.7, n)
        df = df.assign(quote_volume=v * c, trades=rng.integers(100, 500, n).astype(float), taker_buy=tb,
                       taker_buy_quote=tb * c, rv=rng.uniform(0.01, 0.03, n), imbalance_std=rng.uniform(0.1, 0.4, n))
    return df


def test_every_flow_feature_is_causal():
    df = _bars()
    full = M.flow_features(df, "4h")
    for cut in (250, 333):
        part = M.flow_features(df.iloc[:cut].copy(), "4h")
        a, b = full.iloc[:cut][M.FLOW_COLUMNS].to_numpy(), part[M.FLOW_COLUMNS].to_numpy()
        assert np.allclose(a, b, equal_nan=True, rtol=1e-10, atol=1e-12)
    assert full[M.FLOW_COLUMNS].iloc[-1].notna().all()


def test_the_measures_mean_what_the_documentation_says():
    df = _bars(extended=True)
    df["taker_buy"] = df["volume"]  # tout le volume pris par des acheteurs
    df["close"] = np.linspace(100, 140, len(df))  # chemin monotone
    df["open"] = np.r_[100.0, df["close"].to_numpy()[:-1]]
    df["high"], df["low"] = df["close"] * 1.001, df["open"] * 0.999
    f = M.flow_features(df, "4h")
    assert f["buy_share"].iloc[-1] == pytest.approx(1.0) and f["cvd_24"].iloc[-1] == pytest.approx(1.0)
    assert f["efficiency_24"].iloc[-1] == pytest.approx(1.0) and f["mfi_14"].iloc[-1] == pytest.approx(1.0)
    flat = _bars(extended=True)
    flat["volume"] = 100.0
    flat.loc[flat.index[-1], "volume"] = 200.0  # volume double du même créneau des 14 jours précédents
    assert M.flow_features(flat, "4h")["rel_vol_slot"].iloc[-1] == pytest.approx(2.0)


def test_an_ohlcv_only_feed_keeps_the_features_that_do_not_need_the_archive():
    f = M.flow_features(_bars(extended=False), "4h")
    last = f.iloc[-1]
    for k in ("buy_share", "cvd_24", "trades_z", "trade_size_z", "rv_ratio_24", "imbalance_std_24"):
        assert np.isnan(last[k])
    for k in ("dollar_vol_z", "illiq_24", "vwap_dist_24", "rel_vol_slot", "mfi_14", "obv_slope_24", "pv_corr_24", "efficiency_24"):
        assert np.isfinite(last[k])


def test_flow_features_are_attached_to_the_signal_bar_of_each_candidate():
    f = M.flow_features(_bars(), "4h")
    cand = pd.DataFrame({"symbol": ["A/USDC", "A/USDC", "B/USDC"], "strategy": ["x", "x", "x"],
                         "ts": [int(f["ts"].iloc[300]), int(f["ts"].iloc[350]), int(f["ts"].iloc[300])],
                         "decision_ts": [int(f["ts"].iloc[301]), int(f["ts"].iloc[351]), int(f["ts"].iloc[301])]})
    out = M.attach(cand, {"A/USDC": f})
    a = out[out.symbol == "A/USDC"]
    assert a["buy_share"].tolist() == pytest.approx(f["buy_share"].iloc[[300, 350]].tolist())
    assert out[out.symbol == "B/USDC"][M.FLOW_COLUMNS].isna().all(axis=None)


def _cand(n=900, seed=3):
    rng = np.random.default_rng(seed)
    t = 1_600_000_000_000 + 14_400_000 * np.arange(n)
    X = pd.DataFrame(rng.normal(size=(n, len(MODEL_COLUMNS))), columns=MODEL_COLUMNS)
    signal = rng.normal(size=n)
    r = np.where(signal + rng.normal(0, 1, n) > 0, 2.0, -1.0)
    return pd.concat([X, pd.DataFrame({"symbol": "A/USDC", "strategy": "trend_follow", "decision_ts": t, "exit_ts": t + 14_400_000,
                                       "outcome": np.where(r > 0, "target", "stop"), "outcome_r": r, "buy_share": signal})], axis=1)


def test_the_default_model_is_unchanged_and_a_challenger_carries_its_extra_features():
    cand = _cand()
    base = MetaModel("4h", recipe="prudent").fit(cand)
    assert base.feature_names == list(MODEL_COLUMNS) and base.extra_features == []
    chal = MetaModel("4h", recipe="prudent", extra_features=["buy_share"]).fit(cand)
    assert chal.feature_names == list(MODEL_COLUMNS) + ["buy_share"]
    old = MetaModel.__new__(MetaModel)
    old.__setstate__({"timeframe": "4h"})  # modèle enregistré avant cette version
    assert old.extra_features == []


def test_the_walk_forward_trainer_passes_the_extra_features_through():
    from sentinelle.ai.trainer import train_walk_forward

    res = train_walk_forward(_cand(), "4h", extra_features=["buy_share"], with_importance=False, recipe="prudent")
    assert res.eval_model is not None and res.eval_model.feature_names[-1] == "buy_share"
    assert res.report["learner"]["extra_features"] == ["buy_share"]


def test_the_paired_auc_interval_is_zero_for_identical_models_and_positive_for_a_better_one():
    rng = np.random.default_rng(5)
    y = rng.integers(0, 2, 600)
    noise = rng.normal(size=600)
    days = np.arange(600) // 3
    same = M.paired_auc_ci(y, noise, noise, days, draws=200)
    assert same["ecart_auc"] == 0.0 and same["ic95"] == [0.0, 0.0]
    better = M.paired_auc_ci(y, noise, y + noise, days, draws=200)
    assert better["ecart_auc"] > 0.2 and better["ic95"][0] > 0
