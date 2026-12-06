"""Stabilité des résultats de l'IA : calibration historique (« platt ») contre calibration « stable ».

Constat de départ (#227, #228) : la calibration de Platt est ajustée sur une seule période de quelques mois. Quand le
modèle y classe les situations à l'envers, la pente devient négative et les probabilités inversent son classement
pour toute la suite. La calibration « stable » (option de ``train_walk_forward``) s'ajuste sur toutes les prédictions
hors échantillon disponibles avant la sélection (plis de validation + période de calibration, donc plusieurs
régimes) et ne retourne jamais le modèle : une pente nulle ou négative ramène les probabilités au taux de base.

Mesure préenregistrée (``research/scalp-v1/trials.jsonl``, moteur ``ia-stabilite-v1``), en deux épreuves :

1. banc d'essai synthétique (``bench``) : règles cachées connues, signal faible, changement de règle, bruit pur ;
2. marché réel : 8 cryptos USDT en bougies de 4 h (archives publiques Binance vérifiées, jusqu'à août 2026), douze
   origines glissantes dont les périodes de contrôle de 6 mois ne se chevauchent pas (septembre 2020 → août 2026).

Pour une même origine, les deux calibrations partagent exactement le même modèle brut : seule la conversion du score
en probabilité change, donc le seuil, les transactions retenues et le verdict. Simulation exclusive ; le défaut de
l'entraîneur reste « platt » ; aucune adoption sans validation du propriétaire.
"""

from __future__ import annotations

import argparse
import io
import json
import time
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ..market.history import last_continuous
from ..scalp import data as D
from .bench import RULES, learning_rate, make_candidates
from .trainer import build_dataset, train_walk_forward

TIMEFRAME = "4h"
MODES = ("platt", "stable")
# Les 8 cryptos de référence de l'IA (docs/RESULTATS.md), premier mois coté en USDT sur Binance.
SYMBOLS = {"BTC/USDT": "2017-08", "ETH/USDT": "2017-08", "BNB/USDT": "2017-11", "ADA/USDT": "2018-04",
           "XRP/USDT": "2018-05", "LINK/USDT": "2019-01", "DOGE/USDT": "2019-07", "SOL/USDT": "2020-08"}
LAST_MONTH = "2026-08"  # la période réservée (1er septembre → 22 novembre 2026) n'est jamais lue
ORIGINS = [f"{2021 + (2 + 6 * k) // 12}-{(2 + 6 * k) % 12 + 1:02d}-01" for k in range(12)]  # 2021-03-01 … 2026-09-01
HOLDOUT_MONTHS = 6
BENCH_SIZES = (1500, 4000)
BENCH_SEEDS = 5
BENCH_LEARNABLE = ("simple", "combinaison", "courbe", "faible")


def read_bars(path) -> pd.DataFrame:
    """Archive mensuelle de bougies Binance : temps d'ouverture (ms), OHLC et volume."""
    with zipfile.ZipFile(path) as z:
        raw = z.read(z.namelist()[0])
    d = pd.read_csv(io.BytesIO(raw), header=None, usecols=[0, 1, 2, 3, 4, 5])
    if not d.empty and not pd.api.types.is_numeric_dtype(d[0]):  # ligne d'en-tête éventuelle
        d = d.iloc[1:].astype(float)
    d.columns = ["ts", "open", "high", "low", "close", "volume"]
    t = d["ts"].astype("int64").to_numpy()
    d["ts"] = np.where(t > 10**14, t // 1000, t)  # microsecondes -> millisecondes
    return d.astype({"ts": "int64"})


def load_series(symbol: str, first: str, last: str, cache, client: httpx.Client | None = None) -> tuple[pd.DataFrame, dict]:
    """Bougies de 4 h vérifiées (somme de contrôle publiée), mois par mois, sans jamais toucher la période réservée."""
    pair = symbol.replace("/", "")
    frames, missing = [], []
    for month in D.months(first, last):
        D.guard(*D.month_bounds(month))
        name = f"{pair}-{TIMEFRAME}-{month}.zip"
        try:
            path = D._fetch_verified(f"{D.BASE_URL}/{pair}/{TIMEFRAME}/{name}", Path(cache) / pair / TIMEFRAME / name, client)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                missing.append(month)
                continue
            raise
        frames.append(read_bars(path))
    df = pd.concat(frames, ignore_index=True).drop_duplicates("ts").sort_values("ts", kind="stable").reset_index(drop=True)
    df = df[df["ts"] < D.RESERVED_MS[0]].reset_index(drop=True)
    kept = last_continuous(df)
    return kept, {"mois": len(frames), "mois_absents": missing, "bougies": int(len(df)), "bougies_gardees": int(len(kept)),
                  "debut": int(kept["ts"].iloc[0]), "fin": int(kept["ts"].iloc[-1])}


def _ms(day: str) -> int:
    return int(pd.Timestamp(day, tz="UTC").value // 1_000_000)


def holdout_fraction(decisions: np.ndarray, end_ms: int, months: int = HOLDOUT_MONTHS) -> tuple[float, int]:
    """Part de contrôle telle que l'entraîneur commence le contrôle `months` mois avant l'origine `end_ms`."""
    start = int((pd.Timestamp(end_ms, unit="ms", tz="UTC") - pd.DateOffset(months=months)).value // 1_000_000)
    t0, t1 = int(decisions.min()), int(decisions.max())
    return (t1 - start) / (t1 - t0), start


def _summary(res) -> dict:
    rep = res.report
    h, cf = rep.get("holdout") or {}, rep.get("calibration_fit") or {}
    m, b = h.get("model") or {}, h.get("baseline") or {}
    return {"verdict": res.verdict, "mode": (rep.get("summary") or {}).get("mode"), "auc": h.get("auc"), "auc_raw": h.get("auc_raw"),
            "brier": h.get("brier"), "n": m.get("n", 0), "mean_r": m.get("mean_r"), "sum_r": m.get("sum_r", 0.0),
            "base_n": b.get("n", 0), "base_mean_r": b.get("mean_r"), "base_sum_r": b.get("sum_r", 0.0), "threshold": rep.get("threshold"),
            "slope": cf.get("slope"), "slope_fitted": cf.get("slope_fitted"), "inverted": cf.get("inverted"), "flattened": cf.get("flattened")}


def _empty(reason: str) -> dict:
    return {"verdict": reason, "mode": None, "auc": None, "auc_raw": None, "brier": None, "n": 0, "mean_r": None, "sum_r": 0.0,
            "base_n": 0, "base_mean_r": None, "base_sum_r": 0.0, "threshold": None, "slope": None, "slope_fitted": None,
            "inverted": False, "flattened": False, "holdout_start": None}


def origin_case(cand: pd.DataFrame, end_ms: int) -> dict:
    """Une origine : mêmes candidats, même modèle brut, les deux calibrations."""
    sub = cand[cand["decision_ts"] < end_ms].reset_index(drop=True)
    frac, start = holdout_fraction(sub["decision_ts"].to_numpy(), end_ms)
    out = {"origine": pd.Timestamp(end_ms, unit="ms").strftime("%Y-%m-%d"), "controle_debut": pd.Timestamp(start, unit="ms").strftime("%Y-%m-%d"),
           "candidats": int(len(sub)), "part_controle": frac,
           "candidats_au_controle": int((sub["decision_ts"].to_numpy() >= start).sum())}
    if not 0 < frac < 1:
        # v1.1 : aucune situation pendant les 6 mois de contrôle (stratégies sans signal, ex. 2022) ; rien n'est
        # pris, ni par l'une ni par l'autre variante : 0 R pour les deux, origine exclue de la moyenne de Brier.
        for mode in MODES:
            out[mode] = _empty("aucune situation au contrôle")
        return out
    for mode in MODES:
        res = train_walk_forward(sub, TIMEFRAME, holdout_frac=frac, with_importance=False, calibration_mode=mode)
        out[mode] = _summary(res)
        out[mode]["holdout_start"] = res.holdout_start
    return out


def bench_case(rule: str, n: int, seed: int) -> dict:
    """Une épreuve du banc d'essai, les deux calibrations sur les mêmes situations (mêmes graines que ``run_bench``)."""
    cand, p_true = make_candidates(n, rule, seed)
    out = {"rule": rule, "n": n, "seed": seed}
    for mode in MODES:
        res = train_walk_forward(cand, TIMEFRAME, with_importance=False, calibration_mode=mode)
        s = _summary(res)
        if res.holdout_start is not None:
            hold = cand["decision_ts"].to_numpy() >= res.holdout_start
            y = (cand.loc[hold, "outcome_r"].to_numpy() > 0).astype(int)
            oracle = float(roc_auc_score(y, p_true[hold])) if len(np.unique(y)) == 2 else None
            s["rate"] = learning_rate(s["auc"], oracle)
        else:
            s["rate"] = None
        out[mode] = s
    return out


def _mean(values) -> float | None:
    vals = [float(v) for v in values if v is not None and np.isfinite(v)]
    return float(np.mean(vals)) if vals else None


def judge(bench: list[dict], origins: list[dict]) -> dict:
    """Règle de décision préenregistrée (C1 à C4) ; « stabilisation démontrée » seulement si les quatre tiennent."""
    out: dict = {"banc": {}, "reel": {}}
    for mode in MODES:
        learn = [c[mode]["rate"] for c in bench if c["rule"] in BENCH_LEARNABLE]
        out["banc"][mode] = {
            "score": _mean(learn), "adaptation": _mean(c[mode]["rate"] for c in bench if c["rule"] == "changement"),
            "fausses_decouvertes": sum(1 for c in bench if c["rule"] == "bruit" and c[mode]["verdict"] == "validé" and c[mode]["mode"] == "ia"),
            "inversions": sum(1 for c in bench if c[mode]["inverted"]), "ramenes_au_taux_de_base": sum(1 for c in bench if c[mode]["flattened"]),
            "epreuves": len(bench)}
        sums = np.array([o[mode]["sum_r"] or 0.0 for o in origins], dtype=float)
        out["reel"][mode] = {
            "brier_moyen": _mean(o[mode]["brier"] for o in origins), "auc_moyenne": _mean(o[mode]["auc"] for o in origins),
            "auc_sous_0_5": sum(1 for o in origins if o[mode]["auc"] is not None and o[mode]["auc"] < 0.5),
            "inversions": sum(1 for o in origins if o[mode]["inverted"]), "ramenes_au_taux_de_base": sum(1 for o in origins if o[mode]["flattened"]),
            "transactions": int(sum(o[mode]["n"] for o in origins)), "somme_r": float(sums.sum()),
            "r_par_transaction": float(sums.sum() / max(1, sum(o[mode]["n"] for o in origins))),
            "ecart_type_r_par_origine": float(sums.std(ddof=1)) if len(sums) > 1 else None, "pire_origine_r": float(sums.min()),
            "origines_positives": int((sums > 0).sum()), "valides": sum(1 for o in origins if o[mode]["verdict"] == "validé"),
            "valides_sans_battre_tous_les_signaux": sum(1 for o in origins if o[mode]["verdict"] == "validé"
                                                        and (o[mode]["mean_r"] or 0) <= (o[mode]["base_mean_r"] or 0))}
    base = np.array([o["platt"]["base_sum_r"] or 0.0 for o in origins], dtype=float)
    out["reel"]["tous_les_signaux"] = {"somme_r": float(base.sum()), "transactions": int(sum(o["platt"]["base_n"] for o in origins)),
                                       "ecart_type_r_par_origine": float(base.std(ddof=1)) if len(base) > 1 else None,
                                       "pire_origine_r": float(base.min())}
    a, b = out["reel"]["platt"], out["reel"]["stable"]
    d_brier = [o["stable"]["brier"] - o["platt"]["brier"] for o in origins if o["stable"]["brier"] is not None and o["platt"]["brier"] is not None]
    out["reel"]["ecart_brier_moyen"] = _mean(d_brier)
    out["reel"]["origines_brier_meilleur_stable"] = int(sum(1 for d in d_brier if d < 0))
    ba, bb = out["banc"]["platt"], out["banc"]["stable"]
    crit = {
        "C1": out["reel"]["ecart_brier_moyen"] is not None and out["reel"]["ecart_brier_moyen"] <= 0,
        "C2": (b["ecart_type_r_par_origine"] or 0) <= (a["ecart_type_r_par_origine"] or 0) and b["pire_origine_r"] >= a["pire_origine_r"],
        "C3": b["somme_r"] >= a["somme_r"] - 0.02 * a["transactions"],
        "C4": (bb["score"] or 0) >= (ba["score"] or 0) - 0.03 and bb["fausses_decouvertes"] <= ba["fausses_decouvertes"]
              and (bb["adaptation"] or 0) >= (ba["adaptation"] or 0) - 0.05,
    }
    out["criteres"] = crit
    out["decision"] = "stabilisation démontrée" if all(crit.values()) else "stabilisation non démontrée"
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Stabilité de l'IA : calibration « platt » contre « stable » (préenregistrée ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h", help="archives mensuelles de bougies de 4 h")
    ap.add_argument("--out", default="research/scalp-v1/ia-stabilite-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    histories, sources = {}, {}
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        for sym, first in SYMBOLS.items():
            histories[sym], sources[sym] = load_series(sym, first, LAST_MONTH, args.cache, client)
    counts: dict = {}
    cand, _ = build_dataset(histories, TIMEFRAME, counts=counts)
    origins = [origin_case(cand, _ms(day)) for day in ORIGINS]
    bench = [bench_case(rule, n, 1000 * s + n % 997) for rule in RULES for n in BENCH_SIZES for s in range(BENCH_SEEDS)]
    verdict = judge(bench, origins)
    out = {"schema": "ia-stabilite-v1", "status": "mesure préenregistrée ; simulation exclusive ; défaut inchangé ; aucune adoption sans validation",
           "timeframe": TIMEFRAME, "sources": sources, "comptes": counts, "candidats": int(len(cand)), "origines": origins,
           "banc": bench, "jugement": verdict, "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {"candidats": out["candidats"], **verdict}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-stabilite-v1", "kind": "result",
                                 **summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
