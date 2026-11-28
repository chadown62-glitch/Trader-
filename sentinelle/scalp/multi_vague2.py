"""Programme multi-actifs — vague 2 : intrajournalier, mouvements courts, sorties adaptatives, abstention, complémentarité
et allocation discrète, avec un budget fini d'expériences fixé avant calcul (research/multi-v1/trials.jsonl).

Cadrage : SPEC.md, extension du Sprint 5 (programme multi-actifs) ; consigne du propriétaire du 28 novembre 2026 (viser
+1,30 % géométrique net par semaine, drawdown maximal visé de 10 %). La cible est un repère, jamais un critère qui
sélectionne des paramètres. Simulation exclusive, positions longues ou nulles, aucun levier, aucune promotion.

Données réutilisées : bougies d'une minute vérifiées de Binance (data.load_bars) agrégées à l'heure pour BTC, ETH et SOL
(septembre 2020 → août 2026) ; grille journalière de la vague 1 (multi_vague1.prepare_v2, version 2.1) pour l'or,
l'argent, le Nasdaq-100 et le S&P 500. Historique déjà consulté par d'autres études : aucune validation aveugle.

Budget fini (32 configurations par crypto, 96 au total), décision à la clôture de l'heure t, exécution à l'ouverture de
l'heure t + 1, frais par côté sur chaque exécution :
- familles : A momentum court (rendement sur L heures > 1 écart type, L = 4 ou 24) ; B cassure (clôture au-dessus du plus
  haut des N heures précédentes, N = 24 ou 96) ; C volatilité intrajournalière (clôture au-dessus de l'ouverture du jour
  UTC + k × amplitude de la veille, k = 0,5 ou 0,8 ; une entrée par jour, sortie au plus tard à la fin du jour UTC) ;
  D retour après chute (rendement sur L heures < −2 écarts types, L = 4 ou 24) ;
- sorties : « temps » (durée fixe : L heures pour A et D, 48 h pour B, fin du jour pour C ; stop de protection à
  2 ATR) ou « adaptative » (stop suiveur à 3 ATR de 24 h sous la plus haute clôture, recalculé à chaque heure, au plus
  7 jours ; fin du jour pour C) ; un stop touché dans l'heure sort au stop, ou à l'ouverture si elle est en dessous ;
- abstention : sans filtre, ou entrées seulement si la clôture journalière du BTC de la veille dépasse sa moyenne de
  50 jours.

Sélection sans relecture : chaque trimestre à partir du 1er septembre 2021, pour chaque poche (3 cryptos, 4 fonds), la
configuration de meilleur Sharpe sur les 365 jours précédents ; liquidités si ce Sharpe n'est pas positif. Changement de
configuration payé au coût d'un côté.

Portefeuilles (hors échantillon du 1er septembre 2021 au 31 août 2026) : P1 trois poches crypto équipondérées ; P2 sept
poches équipondérées ; P3 tout le capital chaque lundi dans la poche crypto de meilleur Sharpe sur 90 jours (liquidités
si aucun n'est positif) ; P4 P2 à volatilité visée de 10 % par an (jamais plus d'une fois le capital). Rééquilibrage du
lundi payé sur le montant échangé.

Mesures : rendement géométrique net par semaine, drawdown maximal, transactions, coûts doublés, stabilité (années,
trimestres positifs), faisabilité à 30 € (plancher économique de 10 € par achat, dmh.router.economic_minimum).
Jugement : Newey-West unilatéral sur les rendements journaliers, Holm sur les 4 portefeuilles (et, à titre descriptif,
sur les 96 configurations).

Lancement : python -m sentinelle.scalp.multi_vague2 --cache data/scalp-cache
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from . import data, essais, mirror
from . import multi_vague1 as V1

CRYPTO = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT"}
FUNDS = ("OR", "ARGENT", "NASDAQ100", "SP500")
FIRST_MONTH, LAST_MONTH = "2020-09", "2026-08"
OOS_START, LAST_DAY = "2021-09-01", V1.LAST_DAY
HOUR_MS, DAY_MS = 3_600_000, 86_400_000
SIDE = V1.SIDE_COST["crypto"]  # 0,075 % de commission + 0,05 % de glissement par côté
FUND_SIDE = V1.SIDE_COST["fonds"]
FAMILIES = {"A_momentum": (4, 24), "B_cassure": (24, 96), "C_volatilite_jour": (0.5, 0.8), "D_retour_apres_chute": (4, 24)}
EXITS = ("temps", "adaptative")
FILTERS = ("sans_filtre", "btc_sma50")
PROTECT_ATR, TRAIL_ATR, MAX_HOLD_H, VOL_WINDOW_H = 2.0, 3.0, 168, 720
TRAIN_DAYS, P3_DAYS, VOL_DAYS, VOL_TARGET = 365, 90, 60, 0.10
CAPITAL_EUR, FLOOR_EUR = 30.0, V1.ECONOMIC_FLOOR_EUR
TARGET_WEEK, TARGET_DD, ALPHA = 0.013, 0.10, 0.05
REFERENCE_RAPIDE_R2 = {"source": "research/scalp-v1/trials.jsonl (moteur rapide r2, 23 novembre 2026)", "fenetre": "2024-09 → 2026-08",
                       "rendement": 0.1444, "semaines": 106, "drawdown_max": 0.0894, "transactions": 437,
                       "geometrique_hebdomadaire": 1.1444 ** (1 / 106) - 1, "periode_reservee": 0.0096}


def configs() -> list[dict]:
    return [{"famille": f, "parametre": p, "sortie": x, "filtre": g, "nom": f"{f}|{p}|{x}|{g}"}
            for f, ps in FAMILIES.items() for p in ps for x in EXITS for g in FILTERS]


# -- données ------------------------------------------------------------------------------------------------------------
def hourly_from_minutes(full: pd.DataFrame) -> pd.DataFrame:
    """Bougies d'une heure (ouverture, plus haut, plus bas, clôture, volume) à partir de la grille minute ; une heure sans
    aucune minute cotée reprend la clôture précédente (bougie plate, volume nul)."""
    d = full.dropna(subset=["o"])
    hour = (d["t"].to_numpy() // HOUR_MS) * HOUR_MS
    g = d.groupby(hour, sort=True)
    out = pd.DataFrame({"o": g["o"].first(), "h": g["h"].max(), "l": g["l"].min(), "c": g["c"].last(), "v": g["v"].sum()})
    grid = np.arange(out.index[0], out.index[-1] + HOUR_MS, HOUR_MS, dtype="int64")
    out = out.reindex(grid)
    c = out["c"].ffill()
    for k in ("o", "h", "l"):
        out[k] = out[k].fillna(c)
    out["c"], out["v"] = c, out["v"].fillna(0.0)
    return out.rename_axis("t")


def load_hourly(cache, client) -> dict[str, pd.DataFrame]:
    out = {}
    for name, symbol in CRYPTO.items():
        path = Path(cache) / f"{symbol}-1h-{FIRST_MONTH}-{LAST_MONTH}.npz"
        if path.exists():
            z = np.load(path)
            out[name] = pd.DataFrame({k: z[k] for k in ("o", "h", "l", "c", "v")}, index=pd.Index(z["t"], name="t"))
            continue
        full, _ = data.load_bars(symbol, FIRST_MONTH, LAST_MONTH, cache, client=client)
        frame = hourly_from_minutes(full)
        np.savez(path, t=frame.index.to_numpy(), **{k: frame[k].to_numpy(float) for k in ("o", "h", "l", "c", "v")})
        out[name] = frame
    return out


def fingerprint(frame: pd.DataFrame, cols=("o", "h", "l", "c")) -> str:
    return hashlib.sha256(frame[list(cols)].to_csv(float_format="%.17g", lineterminator="\n").encode()).hexdigest()


# -- indicateurs causaux (connus à la clôture de l'heure t) ----------------------------------------------------------
def features(frame: pd.DataFrame, btc: pd.DataFrame) -> dict[str, np.ndarray]:
    o, h, lo, c = (frame[k].to_numpy(float) for k in ("o", "h", "l", "c"))
    t = frame.index.to_numpy()
    logc = np.log(c)
    r1 = np.r_[0.0, np.diff(logc)]
    sd1 = pd.Series(r1).rolling(VOL_WINDOW_H, min_periods=VOL_WINDOW_H).std().to_numpy()
    prev_c = np.r_[c[0], c[:-1]]
    tr = np.maximum(h, prev_c) - np.minimum(lo, prev_c)
    atr = pd.Series(tr).rolling(24, min_periods=24).mean().to_numpy()
    out = {"t": t, "o": o, "h": h, "l": lo, "c": c, "atr": atr}
    for L in sorted({p for f in ("A_momentum", "D_retour_apres_chute") for p in FAMILIES[f]}):
        out[f"ret{L}"] = np.r_[np.full(L, np.nan), c[L:] / c[:-L] - 1]
        out[f"sd{L}"] = sd1 * math.sqrt(L)
    for N in FAMILIES["B_cassure"]:
        out[f"hh{N}"] = pd.Series(h).shift(1).rolling(N, min_periods=N).max().to_numpy()
    day = t // DAY_MS
    frame_days = pd.DataFrame({"day": day, "o": o, "h": h, "l": lo})
    daily = frame_days.groupby("day").agg(o=("o", "first"), h=("h", "max"), l=("l", "min"))
    rng_prev = (daily["h"] - daily["l"]).shift(1)
    out["day"], out["day_open"] = day, daily["o"].reindex(day).to_numpy()
    out["prev_range"] = rng_prev.reindex(day).to_numpy()
    out["last_hour"] = np.r_[day[1:] != day[:-1], True]  # dernière heure du jour UTC
    bt = btc.index.to_numpy() // DAY_MS
    bclose = pd.Series(btc["c"].to_numpy(float)).groupby(bt).last()
    ok = (bclose > bclose.rolling(50, min_periods=50).mean()).shift(1)  # veille seulement
    out["regime_ok"] = ok.reindex(day).eq(True).to_numpy(bool)
    return out


def entry_signal(f: dict, cfg: dict) -> np.ndarray:
    """Signal d'entrée connu à la clôture de chaque heure (vectorisé, aucune donnée postérieure à l'heure)."""
    fam, p = cfg["famille"], cfg["parametre"]
    with np.errstate(invalid="ignore"):
        if fam == "A_momentum":
            sig = f[f"ret{p}"] > f[f"sd{p}"]
        elif fam == "D_retour_apres_chute":
            sig = f[f"ret{p}"] < -2 * f[f"sd{p}"]
        elif fam == "B_cassure":
            sig = f["c"] > f[f"hh{p}"]
        else:
            sig = (f["c"] > f["day_open"] + p * f["prev_range"]) & ~f["last_hour"]
    sig = np.asarray(sig, bool) & np.isfinite(f["atr"])
    if cfg["filtre"] == "btc_sma50":
        sig &= f["regime_ok"]
    return sig


def _time_limit(cfg: dict) -> int:
    fam, p = cfg["famille"], cfg["parametre"]
    if cfg["sortie"] == "adaptative":
        return MAX_HOLD_H
    return {"A_momentum": p, "D_retour_apres_chute": p, "B_cassure": 48}.get(fam, MAX_HOLD_H)


def simulate(f: dict, cfg: dict, side: float) -> dict:
    """Rendements nets par heure, exposition à l'ouverture de chaque heure et transactions (heure d'achat, rendement net)
    d'une configuration : décision à la clôture de l'heure i, exécution à l'ouverture de l'heure i + 1."""
    o, lo, c, atr = (f[k].tolist() for k in ("o", "l", "c", "atr"))
    day, last_hour, sig = f["day"].tolist(), f["last_hour"].tolist(), entry_signal(f, cfg).tolist()
    n = len(c)
    ret, held_open, entries = np.zeros(n), np.zeros(n, bool), np.zeros(n, int)
    trades, trade_at = [], []
    in_pos, pending, stop, best, held, value, entry_i, entry_day = False, None, 0.0, 0.0, 0, 1.0, -1, -1
    limit, adaptive = _time_limit(cfg), cfg["sortie"] == "adaptative"
    intraday = cfg["famille"] == "C_volatilite_jour"
    for i in range(1, n):
        factor, ref = 1.0, c[i - 1]
        if pending == "exit":  # sortie décidée à la clôture précédente, exécutée à l'ouverture
            factor = o[i] / ref * (1 - side)
            value *= factor
            trades.append(value - 1)
            trade_at.append(entry_i)
            in_pos = False
        elif pending == "enter":
            in_pos, ref, factor, value, best, held, entry_i, entry_day = True, o[i], 1 - side, 1 - side, o[i], 0, i, day[i]
            entries[i] = 1
            stop = o[i] - (TRAIL_ATR if adaptive else PROTECT_ATR) * atr[i - 1]
        pending = None
        if in_pos:
            held_open[i] = True
            if lo[i] <= stop:  # stop touché dans l'heure : au stop, ou à l'ouverture si elle est déjà dessous
                px = min(o[i], stop)
                factor *= px / ref * (1 - side)
                value *= px / ref * (1 - side)
                trades.append(value - 1)
                trade_at.append(entry_i)
                in_pos = False
            else:
                factor *= c[i] / ref
                value *= c[i] / ref
                held += 1
                best = max(best, c[i])
                if adaptive and atr[i] == atr[i]:
                    stop = max(stop, best - TRAIL_ATR * atr[i])
                if held >= limit or (intraday and last_hour[i]) or i == n - 1:
                    pending = "exit"
        ret[i] = factor - 1
        if not in_pos and pending is None and i < n - 1 and sig[i] and not (intraday and entry_day == day[i]):
            pending = "enter"
    if in_pos:
        trades.append(value - 1)
        trade_at.append(entry_i)
    return {"ret": ret, "held_open": held_open, "entries": entries, "trades": np.array(trades), "trade_at": np.array(trade_at, int)}


def daily(f: dict, sim: dict) -> pd.DataFrame:
    """Rendement net de chaque jour UTC, exposition à l'ouverture du jour et nombre d'achats du jour."""
    day = f["day"]
    frame = pd.DataFrame({"day": day, "g": 1 + sim["ret"], "held": sim["held_open"], "entries": sim["entries"]})
    g = frame.groupby("day")
    out = pd.DataFrame({"r": g["g"].prod() - 1, "exp": g["held"].first().astype(float), "entries": g["entries"].sum()})
    out.index = pd.to_datetime(out.index * DAY_MS, unit="ms")
    return out


# -- calcul parallèle -------------------------------------------------------------------------------------------------
_FEAT: dict = {}


def _init(feats):
    _FEAT.update(feats)


def _run(task):
    name, k, scale = task
    cfg = configs()[k]
    f = _FEAT[name]
    sim = simulate(f, cfg, SIDE * scale)
    d = daily(f, sim)
    days = pd.to_datetime(f["day"][sim["trade_at"]] * DAY_MS, unit="ms") if len(sim["trade_at"]) else pd.DatetimeIndex([])
    return name, k, scale, d, pd.Series(sim["trades"], index=days)


def run_grid(feats: dict, workers: int | None = None) -> dict:
    tasks = [(n, k, s) for n in feats for k in range(len(configs())) for s in (1, 2)]
    out = {}
    mod = importlib.import_module("sentinelle.scalp.multi_vague2")  # nom importable même lancé comme __main__ (fork ou spawn)
    if workers == 1:
        mod._init(feats)
        results = map(mod._run, tasks)
    else:
        ex = ProcessPoolExecutor(max_workers=workers or os.cpu_count(), initializer=mod._init, initargs=(feats,))
        results = ex.map(mod._run, tasks, chunksize=4)
    for name, k, scale, d, trades in results:
        out[(name, k, scale)] = {"daily": d, "trades": trades}
    if workers != 1:
        ex.shutdown()
    return out


# -- poches journalières des fonds (grille de la vague 1, version 2.1) ------------------------------------------------
def fund_sleeves(prep: dict) -> dict[str, dict]:
    out = {}
    for name in FUNDS:
        x = prep[name]
        new = np.vstack([np.zeros((1, x["pos"].shape[1])), x["pos"]])[:len(x["pos"])]  # position tenue pendant la séance
        idx = pd.DatetimeIndex(x["dates"]).normalize()
        span = pd.date_range(idx[0], LAST_DAY, freq="D")
        r = pd.DataFrame(x["net"], index=idx).reindex(span).fillna(0.0)
        e = pd.DataFrame((new > 0).astype(float), index=idx).reindex(span).ffill().fillna(0.0)
        ent = pd.DataFrame(np.diff(np.vstack([np.zeros((1, new.shape[1])), new]), axis=0) > 0, index=idx).reindex(span).fillna(False)
        out[name] = {"r": r, "exp": e, "entries": ent.astype(int), "labels": x["labels"], "side": FUND_SIDE}
    return out


def crypto_sleeves(grid: dict, scale: int = 1) -> dict[str, dict]:
    out = {}
    names = [c["nom"] for c in configs()]
    for n in CRYPTO:
        ds = [grid[(n, k, scale)]["daily"] for k in range(len(names))]
        idx = ds[0].index
        out[n] = {"r": pd.DataFrame({k: d["r"] for k, d in enumerate(ds)}, index=idx),
                  "exp": pd.DataFrame({k: d["exp"] for k, d in enumerate(ds)}, index=idx),
                  "entries": pd.DataFrame({k: d["entries"] for k, d in enumerate(ds)}, index=idx), "labels": names, "side": SIDE * scale}
    return out


def rebalance_dates(start: str = OOS_START, end: str = LAST_DAY) -> list[pd.Timestamp]:
    return list(pd.date_range(start, end, freq="3MS"))


def _sharpe(x: np.ndarray) -> float:
    sd = x.std(ddof=1) if len(x) > 1 else 0.0
    return float(x.mean() / sd * math.sqrt(365)) if sd > 0 else 0.0


def walk_forward(sleeve: dict, dates=None) -> dict:
    """Poche par sélection trimestrielle sur les 365 jours précédents (aucune date future lue) ; liquidités si le meilleur
    Sharpe n'est pas positif ; changement de configuration payé au coût d'un côté sur l'exposition changée."""
    dates = dates or rebalance_dates()
    r, e, ent = sleeve["r"], sleeve["exp"], sleeve["entries"]
    span = pd.date_range(dates[0], LAST_DAY, freq="D")
    out_r, out_e, out_n = pd.Series(0.0, index=span), pd.Series(0.0, index=span), pd.Series(0, index=span)
    choices, prev = [], None
    for q, nxt in zip(dates, dates[1:] + [pd.Timestamp(LAST_DAY) + pd.Timedelta(days=1)]):
        past = r.loc[q - pd.Timedelta(days=TRAIN_DAYS):q - pd.Timedelta(days=1)]
        scores = np.array([_sharpe(past[k].to_numpy()) for k in r.columns]) if len(past) > 30 else np.zeros(len(r.columns))
        best = int(np.argmax(scores))
        pick = r.columns[best] if scores[best] > 0 else None
        choices.append({"debut": q.strftime("%Y-%m-%d"), "choix": sleeve["labels"][pick] if pick is not None else "liquidités",
                        "sharpe_365j": float(scores[best])})
        window = span[(span >= q) & (span < nxt)]
        if pick is not None:
            out_r[window] = r[pick].reindex(window).fillna(0.0).to_numpy()
            out_e[window] = e[pick].reindex(window).fillna(0.0).to_numpy()
            out_n[window] = ent[pick].reindex(window).fillna(0).to_numpy()
        old = 0.0 if prev is None else float(e[prev].get(q, 0.0))
        new = 0.0 if pick is None else float(e[pick].get(q, 0.0))
        if len(window):
            out_r[window[0]] = (1 + out_r[window[0]]) * (1 - sleeve["side"] * abs(new - old)) - 1
        prev = pick
    return {"r": out_r, "exp": out_e, "entries": out_n, "choix": choices}


# -- portefeuilles ----------------------------------------------------------------------------------------------------
def combine(sleeves: dict[str, dict], sides: dict[str, float]) -> dict:
    """Poches équipondérées, rééquilibrées chaque lundi ; les poids dérivent entre deux lundis ; frais sur le montant
    échangé (exposition au début du jour)."""
    names = list(sleeves)
    idx = sleeves[names[0]]["r"].index
    R = np.column_stack([sleeves[n]["r"].reindex(idx).fillna(0.0).to_numpy() for n in names])
    E = np.column_stack([sleeves[n]["exp"].reindex(idx).fillna(0.0).to_numpy() for n in names])
    side = np.array([sides[n] for n in names])
    w = np.full(len(names), 1 / len(names))
    out = np.zeros(len(idx))
    for i, d in enumerate(idx):
        cost = 0.0
        if d.dayofweek == 0 or i == 0:
            target = np.full(len(names), 1 / len(names))
            cost = float(np.sum(side * np.abs(target - w) * E[i]))
            w = target
        g = w * (1 + R[i])
        out[i] = (g.sum()) * (1 - cost) - 1
        w = g / g.sum() if g.sum() > 0 else w
    n_entries = sum(sleeves[n]["entries"].reindex(idx).fillna(0).to_numpy() for n in names)
    return {"r": pd.Series(out, index=idx), "entries": pd.Series(n_entries, index=idx), "exp": pd.Series(E.mean(axis=1), index=idx)}


def concentrate(sleeves: dict[str, dict], sides: dict[str, float]) -> dict:
    """Tout le capital chaque lundi dans la poche de meilleur Sharpe sur 90 jours (jusqu'à la veille) ; liquidités si
    aucun n'est positif ; changement de poche payé sur les expositions vendue et achetée."""
    names = list(sleeves)
    idx = sleeves[names[0]]["r"].index
    out, ent, exp, held, picks = np.zeros(len(idx)), np.zeros(len(idx)), np.zeros(len(idx)), None, []
    for i, d in enumerate(idx):
        if d.dayofweek == 0 or i == 0:
            past = slice(max(0, i - P3_DAYS), i)
            scores = [_sharpe(sleeves[n]["r"].to_numpy()[past]) if i >= 30 else 0.0 for n in names]
            k = int(np.argmax(scores))
            new = names[k] if scores[k] > 0 else None
            if new != held:
                cost = (sides[held] * sleeves[held]["exp"].iloc[i] if held else 0.0) + (sides[new] * sleeves[new]["exp"].iloc[i] if new else 0.0)
            else:
                cost = 0.0
            held = new
            picks.append({"lundi": d.strftime("%Y-%m-%d"), "poche": held or "liquidités"})
        else:
            cost = 0.0
        if held:
            out[i] = (1 + sleeves[held]["r"].iloc[i]) * (1 - cost) - 1
            ent[i], exp[i] = sleeves[held]["entries"].iloc[i], sleeves[held]["exp"].iloc[i]
        else:
            out[i] = -cost
    return {"r": pd.Series(out, index=idx), "entries": pd.Series(ent, index=idx), "exp": pd.Series(exp, index=idx), "choix": picks}


def vol_target(p: dict, side: float) -> dict:
    """Exposition réduite pour viser 10 % de volatilité annuelle (écart type des 60 jours jusqu'à la veille), jamais
    au-dessus de 1 ; variation d'exposition payée au coût d'un côté."""
    r = p["r"]
    sd = r.rolling(VOL_DAYS, min_periods=VOL_DAYS).std().shift(1) * math.sqrt(365)
    s = (VOL_TARGET / sd).clip(upper=1.0).fillna(0.0)
    cost = side * s.diff().abs().fillna(s.iloc[0]) * p["exp"]
    return {"r": (1 + s * r) * (1 - cost) - 1, "entries": p["entries"], "exp": p["exp"] * s, "echelle_moyenne": float(s.mean())}


# -- mesures ----------------------------------------------------------------------------------------------------------
def metrics(r: pd.Series, entries=None, trades=None) -> dict:
    x = r.to_numpy(float)
    wealth = np.cumprod(1 + x)
    peak = np.maximum.accumulate(np.r_[1.0, wealth])[1:]
    years = r.groupby(r.index.year).apply(lambda v: float(np.prod(1 + v) - 1))
    quarters = r.groupby(r.index.to_period("Q")).apply(lambda v: float(np.prod(1 + v) - 1))
    geo_week = float(wealth[-1] ** (7 / len(x)) - 1) if wealth[-1] > 0 else -1.0
    dd = float((1 - wealth / peak).max())
    out = {"geometrique_hebdomadaire": geo_week, "geometrique_annuel": float(wealth[-1] ** (365 / len(x)) - 1) if wealth[-1] > 0 else -1.0,
           "drawdown_max": dd, "sharpe": _sharpe(x), "p_newey_west": mirror.newey_west_p(x),
           "part_des_trimestres_positifs": float((quarters > 0).mean()), "par_annee": {str(k): v for k, v in years.items()},
           "cible_atteinte": bool(geo_week >= TARGET_WEEK and dd <= TARGET_DD),
           "capital_30_eur_final": CAPITAL_EUR * float(wealth[-1]), "capital_30_eur_minimum": CAPITAL_EUR * float(wealth.min())}
    if entries is not None:
        out["transactions"] = int(np.sum(entries))
    if trades is not None:
        out["transactions"] = int(len(trades))
    if trades is not None and len(trades):
        t = np.asarray(trades)
        gains, losses = t[t > 0].sum(), -t[t < 0].sum()
        out.update({"transactions": int(len(t)), "esperance_par_transaction": float(t.mean()), "part_gagnante": float((t > 0).mean()),
                    "gain_moyen": float(t[t > 0].mean()) if (t > 0).any() else 0.0,
                    "perte_moyenne": float(t[t < 0].mean()) if (t < 0).any() else 0.0,
                    "profit_factor": float(gains / losses) if losses > 0 else None})
    return out


def feasibility_30(kind: str, wealth_min: float) -> dict:
    """Plancher de 10 € par achat ; les parts de fonds dépassent 30 € (aucun fractionnement autorisé)."""
    if kind == "P2" or kind == "P4":
        return {"statut": "irréalisable", "motif": "sept poches de 4,29 € sous le plancher de 10 €, et une part de fonds coûte plus de 30 €"}
    if kind == "P1":
        ok = wealth_min >= 1.0
        return {"statut": "faisable" if ok else "irréalisable dès la première perte",
                "motif": "trois poches de 10 € : toute perte place une poche sous le plancher de 10 €"}
    ok = wealth_min * CAPITAL_EUR >= FLOOR_EUR
    return {"statut": "faisable" if ok else "interrompu", "motif": f"une position de tout le capital ; capital minimal {wealth_min * CAPITAL_EUR:.2f} €"}


def oos(s: pd.Series, start: str = OOS_START, end: str = LAST_DAY) -> pd.Series:
    return s.loc[start:end]


def evaluate(grid: dict, funds: dict) -> dict:
    names = [c["nom"] for c in configs()]
    rows, pvals = [], []
    for n in CRYPTO:
        for k, label in enumerate(names):
            d1, d2 = grid[(n, k, 1)]["daily"], grid[(n, k, 2)]["daily"]
            trades = grid[(n, k, 1)]["trades"]
            m = metrics(oos(d1["r"]), trades=trades.loc[OOS_START:LAST_DAY].to_numpy())
            m2 = metrics(oos(d2["r"]))
            rows.append({"instrument": n, "configuration": label, **m, "geometrique_hebdomadaire_couts_doubles": m2["geometrique_hebdomadaire"]})
            pvals.append(m["p_newey_west"])
    for r, h in zip(rows, essais.holm(pvals)):
        r["p_holm_96"] = h
    portfolios = {}
    for scale in (1, 2):
        cs = crypto_sleeves(grid, scale)
        wf = {n: walk_forward(cs[n]) for n in cs}
        fs = {n: walk_forward({**funds[n], "side": funds[n]["side"] * scale}) for n in funds}
        sides = {**{n: SIDE * scale for n in CRYPTO}, **{n: FUND_SIDE * scale for n in FUNDS}}
        p1 = combine(wf, sides)
        p2 = combine({**wf, **fs}, sides)
        p3 = concentrate(wf, sides)
        p4 = vol_target(p2, float(np.mean(list(sides.values()))))
        portfolios[scale] = {"P1": p1, "P2": p2, "P3": p3, "P4": p4, "poches": {**wf, **fs}}
    base, doubled = portfolios[1], portfolios[2]
    results = {}
    for k in ("P1", "P2", "P3", "P4"):
        r = oos(base[k]["r"])
        m = metrics(r, entries=oos(base[k]["entries"]))
        wealth_min = float(np.cumprod(1 + r.to_numpy()).min())
        results[k] = {**m, "geometrique_hebdomadaire_couts_doubles": metrics(oos(doubled[k]["r"]))["geometrique_hebdomadaire"],
                      "fenetre_2024_09_2026_08": metrics(base[k]["r"].loc["2024-09-01":LAST_DAY]),
                      "faisabilite_30_eur": feasibility_30(k, wealth_min)}
    for k, h in zip(("P1", "P2", "P3", "P4"), essais.holm([results[k]["p_newey_west"] for k in ("P1", "P2", "P3", "P4")])):
        results[k]["p_holm_portefeuilles"] = h
        results[k]["avantage_etabli_holm_5pct"] = bool(h < ALPHA)
    results["P3"]["choix_du_lundi"] = base["P3"]["choix"][-12:]
    results["P4"]["echelle_moyenne"] = base["P4"]["echelle_moyenne"]
    sleeves = {}
    for n, s in base["poches"].items():
        sleeves[n] = {**metrics(oos(s["r"]), entries=oos(s["entries"])), "choix_trimestriels": s["choix"]}
    daily_oos = pd.DataFrame({n: oos(s["r"]) for n, s in base["poches"].items()})
    corr = daily_oos.corr().round(3)
    pairs = [(a, b) for a in range(len(rows)) for b in range(len(rows)) if a < b and rows[a]["instrument"] == rows[b]["instrument"]
             and rows[a]["configuration"].rsplit("|", 1)[0] == rows[b]["configuration"].rsplit("|", 1)[0]]
    filt = [(rows[a], rows[b]) for a, b in pairs]
    reduced = sum(1 for a, b in filt if b["drawdown_max"] < a["drawdown_max"])
    best_sleeve_dd = min(sleeves[n]["drawdown_max"] for n in sleeves)
    preds = {"V1": not any(r["cible_atteinte"] for r in rows), "V2": not any(results[k]["cible_atteinte"] for k in ("P1", "P2", "P3", "P4")),
             "V3": sum(r["geometrique_hebdomadaire_couts_doubles"] < 0 for r in rows) > len(rows) / 2,
             "V4": reduced >= 2 * len(filt) / 3, "V5": results["P2"]["drawdown_max"] < best_sleeve_dd}
    return {"configurations": rows, "poches": sleeves, "portefeuilles": results, "correlations_journalieres_des_poches": corr.to_dict(),
            "abstention": {"paires": len(filt), "drawdown_reduit_par_le_filtre": reduced},
            "predictions_constatees": preds, "reference_rapide_r2": REFERENCE_RAPIDE_R2}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Programme multi-actifs — vague 2 intrajournalière (simulation exclusive)")
    ap.add_argument("--cache", default="data/scalp-cache")
    ap.add_argument("--out", default="research/multi-v1/vague2.json")
    ap.add_argument("--trials", default="research/multi-v1/trials.jsonl")
    ap.add_argument("--workers", type=int, default=None)
    args = ap.parse_args(argv)
    t0 = time.time()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        hourly = load_hourly(args.cache, client)
        ohlc = V1.load_ohlc(args.cache, client)
    feats = {n: features(hourly[n], hourly["BTC"]) for n in CRYPTO}
    grid = run_grid(feats, args.workers)
    funds = fund_sleeves(V1.prepare_v2({n: ohlc[n] for n in FUNDS}, "2.1"))
    res = evaluate(grid, funds)
    series = {n: {"symbole": CRYPTO[n], "debut": pd.to_datetime(hourly[n].index[0], unit="ms").strftime("%Y-%m-%d %H:%M"),
                  "fin": pd.to_datetime(hourly[n].index[-1], unit="ms").strftime("%Y-%m-%d %H:%M"), "heures": int(len(hourly[n])),
                  "sha256_heures": fingerprint(hourly[n])} for n in CRYPTO}
    series.update(V1.series_fingerprints({n: ohlc[n] for n in FUNDS}))
    out = {"schema": "multi-vague2", "status": "préenregistré ; historique déjà consulté ; simulation exclusive ; aucune promotion",
           "parametres": {"hors_echantillon": [OOS_START, LAST_DAY], "cout_par_cote_crypto": SIDE, "cout_par_cote_fonds": FUND_SIDE,
                          "cible_hebdomadaire": TARGET_WEEK, "drawdown_vise": TARGET_DD, "configurations": len(configs()) * len(CRYPTO)},
           "series": series, **res, "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {k: {m: v[m] for m in ("geometrique_hebdomadaire", "drawdown_max", "transactions", "p_holm_portefeuilles", "cible_atteinte")}
               for k, v in res["portefeuilles"].items()}
    print(json.dumps(summary, ensure_ascii=False))
    if args.trials:
        best = sorted(res["configurations"], key=lambda r: -r["geometrique_hebdomadaire"])[:5]
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "multi-vague2", "kind": "result",
                                 "portefeuilles": summary, "predictions_constatees": res["predictions_constatees"],
                                 "configurations_les_plus_rentables": [{k: r[k] for k in ("instrument", "configuration", "geometrique_hebdomadaire",
                                                                                          "drawdown_max", "p_holm_96")} for r in best]},
                                ensure_ascii=False) + "\n")
    return out


if __name__ == "__main__":
    main()
