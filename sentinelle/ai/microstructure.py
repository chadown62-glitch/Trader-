"""Données de marché enrichies et caractéristiques de flux pour l'IA (demande du propriétaire du 6 décembre 2026).

L'IA apprenait sur les seules colonnes OHLCV : prix d'ouverture, haut, bas, clôture et volume. Les archives publiques
de Binance (data.binance.vision, déjà autorisées et vérifiées par somme de contrôle) publient pour chaque minute cinq
informations de plus, que ce module lit et agrège :
- le volume en dollars (``quote_volume``) ;
- le nombre de transactions (``trades``) ;
- le volume acheté à l'initiative des acheteurs (``taker_buy``, en actif et en dollars) ;
- et, en agrégeant les minutes, des mesures internes à chaque bougie : volatilité réalisée, dispersion du flux.

Chaque caractéristique ci-dessous n'utilise que les bougies déjà clôturées (test de causalité). Elle est sans unité,
pour qu'un même modèle apprenne sur plusieurs cryptos. Elle vaut NaN quand la donnée source manque : un flux OHLCV seul
garde les caractéristiques qui n'en dépendent pas. Les fenêtres sont comptées en bougies, comme dans features.py.

| Caractéristique | Ce qu'elle mesure | Pourquoi un trader la regarde |
|---|---|---|
| buy_share | part du volume prise par des acheteurs au marché | pression acheteuse réelle, au-delà de la couleur de la bougie |
| buy_share_z | écart de cette part à sa moyenne des 24 dernières bougies | une pression anormale précède souvent la poursuite ou l'épuisement |
| cvd_24, cvd_168 | delta cumulé (achats − ventes au marché) rapporté au volume, sur 24 et 168 bougies | qui domine le flux sur la semaine et le mois |
| trades_z | activité : nombre de transactions par rapport aux 168 dernières bougies | l'intérêt du marché monte avant ou pendant les grands mouvements |
| trade_size_z | taille moyenne d'une transaction en dollars, comparée à son historique | des ordres plus gros signalent des acteurs plus importants |
| dollar_vol_z | volume en dollars par rapport aux 168 dernières bougies | liquidité disponible et conviction du mouvement |
| illiq_24 | illiquidité d'Amihud : variation de prix par dollar échangé (logarithme) | un marché mince bouge plus pour un même montant : risque et coût |
| vwap_dist_24 | écart de la clôture au prix moyen pondéré par le volume des 24 bougies, en ATR | où se situe le prix par rapport au prix payé en moyenne par le marché |
| rel_vol_slot | volume rapporté à la médiane du même créneau horaire des 14 jours précédents | un volume inhabituel pour l'heure, et non un simple effet de séance |
| mfi_14 | indice de flux monétaire (RSI pondéré par le volume), de 0 à 1 | surachat ou survente confirmés par le volume |
| obv_slope_24 | pente du volume cumulé signé (OBV) sur 24 bougies, rapportée au volume | accumulation ou distribution |
| pv_corr_24 | corrélation entre rendement et variation du volume sur 24 bougies | un mouvement soutenu par le volume, ou au contraire sans conviction |
| rv_ratio_24 | volatilité réalisée minute par minute rapportée à la volatilité de clôture à clôture | bruit intra-bougie et retours à la moyenne contre tendance nette |
| imbalance_std_24 | dispersion, minute par minute, du déséquilibre acheteurs/vendeurs | flux heurté (combat) ou régulier (programme) |
| efficiency_24 | efficacité du chemin : déplacement net divisé par le trajet parcouru | tendance propre ou marché en dents de scie |

Le module expose aussi l'étude préenregistrée qui mesure l'apport de ces caractéristiques à l'IA (ablation appariée,
même entraîneur, mêmes périodes) : ``python -m sentinelle.ai.microstructure``. Simulation exclusive : rien n'est promu.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from ..config import timeframe_ms
from .features import bars_per_day
from .indicators import atr

MINUTE_MS = 60_000
MINUTE_COLUMNS = ["t", "o", "h", "l", "c", "v", "qv", "n", "tb", "tbq"]
EXTRA_COLUMNS = ["quote_volume", "trades", "taker_buy", "taker_buy_quote", "rv", "imbalance_std", "minutes"]
FLOW_COLUMNS = [
    "buy_share", "buy_share_z", "cvd_24", "cvd_168", "trades_z", "trade_size_z", "dollar_vol_z", "illiq_24",
    "vwap_dist_24", "rel_vol_slot", "mfi_14", "obv_slope_24", "pv_corr_24", "rv_ratio_24", "imbalance_std_24",
    "efficiency_24",
]


# -- lecture et agrégation ----------------------------------------------------------------------------------------------
def read_month_full(path) -> pd.DataFrame:
    """Archive d'une minute Binance, toutes colonnes utiles : ouverture (ms), OHLC, volume, volume en dollars, nombre de
    transactions, volume acheteur en actif et en dollars."""
    with zipfile.ZipFile(path) as z:
        raw = z.read(z.namelist()[0])
    d = pd.read_csv(io.BytesIO(raw), header=None, usecols=[0, 1, 2, 3, 4, 5, 7, 8, 9, 10])
    if not d.empty and not pd.api.types.is_numeric_dtype(d[0]):  # ligne d'en-tête éventuelle
        d = d.iloc[1:].astype(float)
    d.columns = MINUTE_COLUMNS
    t = d["t"].astype("int64")
    d["t"] = np.where(t > 10**14, t // 1000, t)  # microsecondes -> millisecondes
    return d


def aggregate(minutes: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Bougies de ``timeframe`` à partir des minutes : OHLCV, colonnes enrichies et mesures internes à la bougie.
    Une bougie n'existe que si au moins une minute est publiée ; ``minutes`` donne la couverture."""
    tf = timeframe_ms(timeframe)
    m = minutes.drop_duplicates("t").sort_values("t").reset_index(drop=True)
    m = m[np.isfinite(m[["o", "h", "l", "c"]]).all(axis=1) & (m["c"] > 0)]
    key = (m["t"].to_numpy("int64") // tf) * tf
    r = np.log(m["c"]).diff()
    r[np.r_[True, key[1:] != key[:-1]]] = np.log(m["c"] / m["o"])[np.r_[True, key[1:] != key[:-1]]]  # première minute
    imb = (2 * m["tb"] - m["v"]) / m["v"].where(m["v"] > 0)
    g = m.assign(key=key, r2=r ** 2, imb=imb).groupby("key", sort=True)
    out = pd.DataFrame({
        "ts": g["t"].first().index.to_numpy("int64"),
        "open": g["o"].first().to_numpy(), "high": g["h"].max().to_numpy(), "low": g["l"].min().to_numpy(),
        "close": g["c"].last().to_numpy(), "volume": g["v"].sum().to_numpy(),
        "quote_volume": g["qv"].sum().to_numpy(), "trades": g["n"].sum().to_numpy(),
        "taker_buy": g["tb"].sum().to_numpy(), "taker_buy_quote": g["tbq"].sum().to_numpy(),
        "rv": np.sqrt(g["r2"].sum().to_numpy()), "imbalance_std": g["imb"].std().to_numpy(),
        "minutes": g["t"].size().to_numpy(),
    })
    return out.reset_index(drop=True)


# -- caractéristiques de flux -------------------------------------------------------------------------------------------
def _z(x: pd.Series, n: int) -> pd.Series:
    mean = x.rolling(n, min_periods=n).mean()
    sd = x.rolling(n, min_periods=n).std()
    return (x - mean) / sd.replace(0.0, np.nan)


def _col(df: pd.DataFrame, name: str) -> pd.Series:
    return df[name].astype(float) if name in df else pd.Series(np.nan, index=df.index)


def flow_features(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Caractéristiques de flux d'un actif. ``df`` : bougies clôturées triées (ts, open, high, low, close, volume et, si
    disponibles, quote_volume, trades, taker_buy, rv, imbalance_std). Chaque valeur à la bougie t n'utilise que ≤ t."""
    c, h, l, v = (df[k].astype(float) for k in ("close", "high", "low", "volume"))
    qv = _col(df, "quote_volume")
    qv = qv.where(qv.notna(), c * v)  # sans volume en dollars publié : clôture × volume (approximation déclarée)
    trades, tb = _col(df, "trades"), _col(df, "taker_buy")
    out = pd.DataFrame({"ts": df["ts"].to_numpy()}, index=df.index)
    vpos = v.where(v > 0)
    share = tb / vpos
    out["buy_share"] = share
    out["buy_share_z"] = _z(share, 24)
    delta = 2 * tb - v
    out["cvd_24"] = delta.rolling(24, min_periods=24).sum() / vpos.rolling(24, min_periods=24).sum()
    out["cvd_168"] = delta.rolling(168, min_periods=168).sum() / vpos.rolling(168, min_periods=168).sum()
    out["trades_z"] = _z(np.log(trades.where(trades > 0)), 168)
    out["trade_size_z"] = _z(np.log((qv / trades.where(trades > 0)).where(qv > 0)), 168)
    out["dollar_vol_z"] = _z(np.log(qv.where(qv > 0)), 168)
    r1 = np.log(c).diff()
    out["illiq_24"] = np.log((r1.abs() / qv.where(qv > 0)).rolling(24, min_periods=24).mean() * 1e9)
    vwap = qv.rolling(24, min_periods=24).sum() / vpos.rolling(24, min_periods=24).sum()
    out["vwap_dist_24"] = (c - vwap) / atr(df, 14).replace(0.0, np.nan)
    bpd = bars_per_day(timeframe)
    slot = (df["ts"].to_numpy("int64") // timeframe_ms(timeframe)) % bpd
    past = v.groupby(slot).transform(lambda s: s.shift(1).rolling(14, min_periods=14).median())
    out["rel_vol_slot"] = v / past.replace(0.0, np.nan)
    typical = (h + l + c) / 3
    flow = typical * v
    up = flow.where(typical > typical.shift(1), 0.0).rolling(14, min_periods=14).sum()
    down = flow.where(typical < typical.shift(1), 0.0).rolling(14, min_periods=14).sum()
    out["mfi_14"] = up / (up + down).replace(0.0, np.nan)
    obv = (np.sign(r1).fillna(0.0) * v).cumsum()
    out["obv_slope_24"] = obv.diff(24) / vpos.rolling(24, min_periods=24).sum()
    dv = np.log(vpos).diff()
    out["pv_corr_24"] = r1.rolling(24, min_periods=24).corr(dv)
    rv = _col(df, "rv")
    cc = r1.rolling(24, min_periods=24).std()
    out["rv_ratio_24"] = np.sqrt((rv ** 2).rolling(24, min_periods=24).mean()) / cc.replace(0.0, np.nan)
    out["imbalance_std_24"] = _col(df, "imbalance_std").rolling(24, min_periods=24).mean()
    path = c.diff().abs().rolling(24, min_periods=24).sum()
    out["efficiency_24"] = (c - c.shift(24)).abs() / path.replace(0.0, np.nan)
    return out.replace([np.inf, -np.inf], np.nan)


def attach(cand: pd.DataFrame, flows: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Joint aux candidats de l'IA (labeling.label_candidates) les caractéristiques de flux de leur bougie de signal
    (colonne ``ts`` du candidat = ouverture de la bougie clôturée sur laquelle il est décidé)."""
    parts = []
    for sym, part in cand.groupby("symbol", sort=False):
        f = flows.get(sym)
        if f is None:
            parts.append(part.assign(**{k: np.nan for k in FLOW_COLUMNS}))
            continue
        parts.append(part.drop(columns=[k for k in FLOW_COLUMNS if k in part]).merge(f[["ts", *FLOW_COLUMNS]], on="ts", how="left"))
    out = pd.concat(parts, ignore_index=True) if parts else cand.assign(**{k: np.nan for k in FLOW_COLUMNS})
    return out.sort_values(["decision_ts", "symbol", "strategy"]).reset_index(drop=True)


# -- étude préenregistrée : apport des caractéristiques de flux à l'IA ---------------------------------------------------
UNIVERSE = {"BTC/USDC": "2023-09", "ETH/USDC": "2023-09", "BNB/USDC": "2023-09", "SOL/USDC": "2023-12",
            "XRP/USDC": "2023-12", "ADA/USDC": "2023-12", "AVAX/USDC": "2024-01", "DOT/USDC": "2024-01",
            "LINK/USDC": "2024-01", "SUI/USDC": "2024-01", "NEAR/USDC": "2024-03", "APT/USDC": "2024-04",
            "LTC/USDC": "2024-04", "TRX/USDC": "2024-09"}  # paires et premiers mois de l'univers disjoint de #218
LAST_MONTH = "2026-08"  # la période réservée (1er septembre → 22 novembre 2026) n'est pas lue
TIMEFRAME = "4h"  # granularité par défaut de l'IA (config.py)
SEED, BLOCK_DAYS, DRAWS = 20261206, 7, 2000


def load_history(symbol: str, first: str, last: str, cache, client, timeframe: str = TIMEFRAME) -> tuple[pd.DataFrame, dict]:
    from ..scalp import data

    pair = symbol.replace("/", "")
    frames, files = [], []
    for month in data.months(first, last):
        path = data.download_month(pair, month, cache, client=client)
        files.append([month, hashlib.sha256(Path(path).read_bytes()).hexdigest()])
        frames.append(aggregate(read_month_full(path), timeframe))
    bars = pd.concat(frames, ignore_index=True).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
    expected = timeframe_ms(timeframe) // MINUTE_MS
    return bars, {"bougies": int(len(bars)), "incompletes": int((bars["minutes"] < expected).sum()),
                  "archives": len(files), "sha256_archives": hashlib.sha256(json.dumps(files).encode()).hexdigest()}


def holdout_set(cand: pd.DataFrame, holdout_start: int) -> pd.DataFrame:
    """Même période de contrôle que trainer.train_walk_forward (situations résolues avant la dernière décision)."""
    d = pd.to_numeric(cand["decision_ts"], errors="coerce")
    e = pd.to_numeric(cand["exit_ts"], errors="coerce")
    t1 = int(d[np.isfinite(d)].max())
    ok = cand["outcome"].notna() & np.isfinite(cand["outcome_r"]) & np.isfinite(d) & np.isfinite(e) & (e >= d) & (e < t1)
    res = cand.loc[ok]
    return res[(res.decision_ts >= holdout_start) & (res.decision_ts < t1) & (res.exit_ts < t1)].sort_values("decision_ts", kind="stable")


def paired_auc_ci(y: np.ndarray, p_a: np.ndarray, p_b: np.ndarray, days: np.ndarray, *, seed: int = SEED,
                  block: int = BLOCK_DAYS, draws: int = DRAWS) -> dict:
    """Écart d'AUC (b − a) sur les mêmes situations, intervalle à 95 % par rééchantillonnage de blocs de jours."""
    from sklearn.metrics import roc_auc_score

    def auc(mask):
        yy = y[mask]
        return None if len(np.unique(yy)) < 2 else roc_auc_score(yy, p_b[mask]) - roc_auc_score(yy, p_a[mask])

    blocks = (days - days.min()) // block
    ids = np.unique(blocks)
    rng = np.random.default_rng(seed)
    diffs = []
    for _ in range(draws):
        pick = rng.choice(ids, size=len(ids), replace=True)
        idx = np.concatenate([np.flatnonzero(blocks == b) for b in pick])
        val = auc(idx)
        if val is not None:
            diffs.append(val)
    diffs = np.asarray(diffs)
    return {"ecart_auc": float(auc(np.arange(len(y)))), "ic95": [float(np.quantile(diffs, 0.025)), float(np.quantile(diffs, 0.975))],
            "part_des_tirages_positifs": float((diffs > 0).mean()), "tirages": int(len(diffs)), "bloc_jours": block}


def summarize(res) -> dict:
    rep = res.report
    keys = ("auc", "brier", "n_candidates")
    hold = rep.get("holdout", {})
    return {"verdict": res.verdict, "plis": [{k: f.get(k) for k in ("fold", "train", "test", "auc", "base_mean_r")} for f in rep.get("folds", [])],
            "auc_selection": rep.get("oos_auc"), "controle": {k: hold.get(k) for k in keys},
            "controle_modele": hold.get("model"), "controle_tous_signaux": hold.get("baseline"),
            "seuil": rep.get("threshold"), "importance": rep.get("importance"), "learner": rep.get("learner"),
            "split_counts": rep.get("split_counts")}


def main(argv=None):
    from .labeling import model_matrix
    from .trainer import build_dataset, train_walk_forward

    ap = argparse.ArgumentParser(description="Apport des caractéristiques de flux à l'IA (ablation préenregistrée ; simulation)")
    ap.add_argument("--cache", default="data/scalp-cache", help="archives d'une minute des paires USDC")
    ap.add_argument("--out", default="research/scalp-v1/ia-flux-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    histories, sources = {}, {}
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        for sym, first in UNIVERSE.items():
            histories[sym], sources[sym] = load_history(sym, first, LAST_MONTH, args.cache, client)
    counts = {}
    ohlcv = {s: b[["ts", "open", "high", "low", "close", "volume"]] for s, b in histories.items()}
    cand, _ = build_dataset(ohlcv, TIMEFRAME, counts=counts)
    flows = {s: flow_features(b, TIMEFRAME) for s, b in histories.items()}
    cand = attach(cand, flows)
    base = train_walk_forward(cand, TIMEFRAME)
    flux = train_walk_forward(cand, TIMEFRAME, extra_features=FLOW_COLUMNS)
    out = {"schema": "ia-flux-v1", "status": "ablation préenregistrée ; même entraîneur et mêmes périodes ; simulation exclusive ; aucune promotion",
           "timeframe": TIMEFRAME, "univers": UNIVERSE, "dernier_mois": LAST_MONTH, "sources": sources, "comptes": counts,
           "candidats": int(len(cand)), "caracteristiques_flux": FLOW_COLUMNS,
           "couverture_flux": {k: float(cand[k].notna().mean()) for k in FLOW_COLUMNS},
           "modele_actuel": summarize(base), "modele_flux": summarize(flux)}
    if base.eval_model is not None and flux.eval_model is not None and base.holdout_start == flux.holdout_start:
        hold = holdout_set(cand, base.holdout_start)
        y = (hold["outcome_r"].to_numpy() > 0).astype(int)
        p_a = base.eval_model.raw_proba(model_matrix(hold, base.eval_model.feature_names))
        p_b = flux.eval_model.raw_proba(model_matrix(hold, flux.eval_model.feature_names))
        out["controle_apparie"] = {"situations": int(len(hold)), **paired_auc_ci(y, p_a, p_b, hold["decision_ts"].to_numpy() // 86_400_000)}
    fa = [f["auc"] for f in out["modele_actuel"]["plis"]]
    fb = {f["fold"]: f["auc"] for f in out["modele_flux"]["plis"]}
    out["plis_ameliores"] = int(sum(1 for f in out["modele_actuel"]["plis"] if f["auc"] is not None and fb.get(f["fold"]) is not None
                                    and fb[f["fold"]] > f["auc"])) if fa else 0
    out["seconds"] = round(time.time() - t0)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {k: out[k] for k in ("candidats", "plis_ameliores")} | {
        "actuel": {"auc_controle": out["modele_actuel"]["controle"]["auc"], "modele": out["modele_actuel"]["controle_modele"]},
        "flux": {"auc_controle": out["modele_flux"]["controle"]["auc"], "modele": out["modele_flux"]["controle_modele"]},
        "apparie": out.get("controle_apparie")}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-flux-v1", "kind": "result",
                                 **summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
