"""Part de hasard des résultats de l'IA : ensachage du modèle, puis élargissement de l'univers tradé.

Demande du propriétaire (6 décembre 2026) : « diminue le taux d'aléatoire, puis augmente le nombre d'actifs
tradables ». Deux leviers, mesurés sur les mêmes origines glissantes que ``stabilite`` (12 contrôles de 6 mois sans
chevauchement, septembre 2020 → août 2026, bougies de 4 h, archives publiques Binance vérifiées) :

A. **ensachage** (``bags``) : la moyenne de 10 modèles appris sur des rééchantillonnages par blocs d'un mois réduit
   la part des prédictions due au hasard de l'échantillon d'apprentissage ;
B. **univers élargi** : les 8 cryptos actuelles (``SYMBOLS`` de ``stabilite``) plus les 7 autres paires USDC de
   l'univers figé de #218 (AVAX, DOT, SUI, NEAR, APT, LTC, TRX), soit 15, historique pris en USDT.

Mesures, pour chaque bras (univers × modèle) :

- **probabilité de hasard** : probabilité qu'un tirage au hasard du même nombre de situations, dans chaque période de
  contrôle, fasse au moins aussi bien que les transactions retenues par l'IA (10 000 tirages) ;
- **régularité** : moyenne des R cumulés par période divisée par leur écart-type ;
- **R par transaction** ;
- **portefeuille de 30 €** : au plus 3 positions ouvertes à la fois (plancher de 10 € par position), priorité à la
  meilleure espérance de l'IA.

Simulation exclusive ; défauts de l'IA et liste des cryptos inchangés ; aucune adoption sans validation du propriétaire.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from .labeling import non_overlapping
from .stabilite import LAST_MONTH, ORIGINS, SYMBOLS, _ms, holdout_fraction, load_series
from .trainer import build_dataset, train_walk_forward

TIMEFRAME = "4h"
EXTRA = {"AVAX/USDT": "2020-09", "DOT/USDT": "2020-08", "SUI/USDT": "2023-05", "NEAR/USDT": "2020-10",
         "APT/USDT": "2022-10", "LTC/USDT": "2017-12", "TRX/USDT": "2018-06"}
UNIVERSES = {"8": dict(SYMBOLS), "15": {**SYMBOLS, **EXTRA}}
BAGS = 10
MODELS = {"actuel": 0, "ensache": BAGS}
DRAWS = 10_000
SEED = 20261206
MAX_POSITIONS = 3  # 30 € fictifs, plancher de 10 € par position
JUMP = 5.0  # variation d'une bougie de 4 h au-delà de ×5 ou ÷5 : changement d'unité (redénomination), pas un prix


def after_redenomination(df: pd.DataFrame) -> pd.DataFrame:
    """Garde la partie postérieure au dernier saut d'unité (ex. redénomination), pour ne pas calculer d'indicateur à travers."""
    c = df["close"].to_numpy(dtype=float)
    ratio = c[1:] / c[:-1]
    jumps = np.flatnonzero((ratio > JUMP) | (ratio < 1 / JUMP))
    return df if len(jumps) == 0 else df.iloc[jumps[-1] + 1:].reset_index(drop=True)


def holdout_frame(sub: pd.DataFrame, hold_start: int) -> pd.DataFrame:
    """Même période de contrôle que l'entraîneur : situations résolues avant la dernière décision."""
    d = pd.to_numeric(sub["decision_ts"], errors="coerce")
    e = pd.to_numeric(sub["exit_ts"], errors="coerce")
    t1 = int(d[np.isfinite(d)].max())
    ok = sub["outcome"].notna() & np.isfinite(sub["outcome_r"]) & np.isfinite(d) & np.isfinite(e) & (e >= d) & (e < t1)
    res = sub.loc[ok].sort_values("decision_ts", kind="stable").reset_index(drop=True)
    return res[(res.decision_ts >= hold_start) & (res.decision_ts < t1) & (res.exit_ts < t1)].reset_index(drop=True)


def capped(trades: pd.DataFrame, max_positions: int = MAX_POSITIONS) -> np.ndarray:
    """Transactions réellement prises avec au plus `max_positions` positions ouvertes (priorité à la meilleure espérance)."""
    order = trades.sort_values(["decision_ts", "er"], ascending=[True, False], kind="stable")
    open_exits: list[int] = []
    taken = []
    for idx, row in order.iterrows():
        open_exits = [x for x in open_exits if x > row["decision_ts"]]
        if len(open_exits) < max_positions:
            open_exits.append(int(row["exit_ts"]))
            taken.append(idx)
    return trades.loc[taken, "outcome_r"].to_numpy(dtype=float)


def origin_trades(cand: pd.DataFrame, end_ms: int, bags: int) -> dict:
    """Une origine : entraînement, puis transactions retenues par l'IA et réservoir de toutes les situations du contrôle."""
    sub = cand[cand["decision_ts"] < end_ms].reset_index(drop=True)
    frac, start = holdout_fraction(sub["decision_ts"].to_numpy(), end_ms)
    out = {"origine": pd.Timestamp(end_ms, unit="ms").strftime("%Y-%m-%d"), "candidats": int(len(sub))}
    if not 0 < frac < 1:
        return {**out, "verdict": "aucune situation au contrôle", "pool": [], "ai": [], "ai_capped": [], "n_rapport": 0}
    res = train_walk_forward(sub, TIMEFRAME, holdout_frac=frac, with_importance=False, bags=bags)
    if res.eval_model is None or res.holdout_start is None:
        return {**out, "verdict": res.verdict, "pool": [], "ai": [], "ai_capped": [], "n_rapport": 0}
    hold = holdout_frame(sub, res.holdout_start)
    _, er = res.eval_model.predict(hold)
    take = non_overlapping(hold, er >= res.report["threshold"])
    chosen = hold.loc[take].assign(er=er[take])
    return {**out, "verdict": res.verdict, "mode": res.report["summary"]["mode"], "seuil": res.report["threshold"],
            "pool": hold["outcome_r"].astype(float).tolist(), "ai": chosen["outcome_r"].astype(float).tolist(),
            "ai_capped": capped(chosen).tolist(), "n_rapport": int(res.report["holdout"]["model"]["n"])}


def chance_probability(origins: list[dict], draws: int = DRAWS, seed: int = SEED) -> float | None:
    """P(hasard ≥ IA) : tirage, dans chaque période, du même nombre de situations que l'IA parmi toutes celles proposées."""
    rng = np.random.default_rng(seed)
    parts = [(np.asarray(o["pool"], dtype=float), len(o["ai"])) for o in origins if o["ai"]]
    if not parts:
        return None
    ai_total = sum(float(np.sum(o["ai"])) for o in origins)
    random_totals = np.zeros(draws)
    for pool, n in parts:
        for lo in range(0, draws, 1000):  # par paquets : mémoire bornée même avec des milliers de situations
            hi = min(draws, lo + 1000)
            idx = np.argsort(rng.random((hi - lo, len(pool))), axis=1)[:, :n]
            random_totals[lo:hi] += pool[idx].sum(axis=1)
    return float((1 + np.sum(random_totals >= ai_total - 1e-12)) / (1 + draws))


def arm_summary(origins: list[dict]) -> dict:
    sums = np.array([float(np.sum(o["ai"])) for o in origins])
    capped_sums = np.array([float(np.sum(o["ai_capped"])) for o in origins])
    n = int(sum(len(o["ai"]) for o in origins))
    sd = float(sums.std(ddof=1)) if len(sums) > 1 else None
    return {"transactions": n, "somme_r": float(sums.sum()), "r_par_transaction": float(sums.sum() / n) if n else None,
            "r_par_periode": sums.round(3).tolist(), "ecart_type": sd, "regularite": float(sums.mean() / sd) if sd else None,
            "periodes_positives": int((sums > 0).sum()), "pire_periode": float(sums.min()),
            "probabilite_hasard": chance_probability(origins),
            "portefeuille_30": {"transactions": int(sum(len(o["ai_capped"]) for o in origins)), "somme_r": float(capped_sums.sum()),
                                "pire_periode": float(capped_sums.min()), "periodes_positives": int((capped_sums > 0).sum())},
            "situations_proposees": int(sum(len(o["pool"]) for o in origins)),
            "concordance_rapport": all(len(o["ai"]) == o["n_rapport"] for o in origins)}


def judge(arms: dict) -> dict:
    """Règles préenregistrées : A (ensachage, univers actuel de 8) et B (15 contre 8, modèle actuel)."""
    def ok(x):
        return x is not None

    a0, a1 = arms["8|actuel"], arms["8|ensache"]
    b8, b15 = arms["8|actuel"], arms["15|actuel"]
    A = {"A1": ok(a1["probabilite_hasard"]) and ok(a0["probabilite_hasard"]) and a1["probabilite_hasard"] < a0["probabilite_hasard"],
         "A2": ok(a1["regularite"]) and ok(a0["regularite"]) and a1["regularite"] >= a0["regularite"],
         "A3": ok(a1["r_par_transaction"]) and ok(a0["r_par_transaction"]) and a1["r_par_transaction"] >= a0["r_par_transaction"] - 0.02}
    B = {"B1": ok(b15["probabilite_hasard"]) and ok(b8["probabilite_hasard"]) and b15["probabilite_hasard"] < b8["probabilite_hasard"],
         "B2": ok(b15["regularite"]) and ok(b8["regularite"]) and b15["regularite"] >= b8["regularite"],
         "B3": ok(b15["r_par_transaction"]) and ok(b8["r_par_transaction"]) and b15["r_par_transaction"] >= b8["r_par_transaction"] - 0.02,
         "B4": b15["portefeuille_30"]["somme_r"] >= b8["portefeuille_30"]["somme_r"]}
    return {"A": A, "decision_A": "aléatoire réduit" if all(A.values()) else "réduction de l'aléatoire non démontrée",
            "B": B, "decision_B": "élargissement favorable" if all(B.values()) else "élargissement non démontré"}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Part de hasard de l'IA : ensachage et univers élargi (préenregistré ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h")
    ap.add_argument("--out", default="research/scalp-v1/ia-hasard-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    series, sources = {}, {}
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        for sym, first in UNIVERSES["15"].items():
            df, info = load_series(sym, first, LAST_MONTH, args.cache, client)
            kept = after_redenomination(df)
            series[sym], sources[sym] = kept, {**info, "apres_changement_d_unite": int(len(kept)), "debut_garde": int(kept["ts"].iloc[0])}
    arms, detail, counts = {}, {}, {}
    for uni, symbols in UNIVERSES.items():
        counts[uni] = {}
        cand, _ = build_dataset({s: series[s] for s in symbols}, TIMEFRAME, counts=counts[uni])
        for model, bags in MODELS.items():
            origins = [origin_trades(cand, _ms(day), bags) for day in ORIGINS]
            arms[f"{uni}|{model}"] = {"candidats": int(len(cand)), **arm_summary(origins)}
            detail[f"{uni}|{model}"] = [{k: v for k, v in o.items() if k not in ("pool", "ai", "ai_capped")}
                                        | {"n": len(o["ai"]), "somme_r": float(np.sum(o["ai"])), "proposees": len(o["pool"])} for o in origins]
    verdict = judge(arms)
    out = {"schema": "ia-hasard-v1", "status": "mesure préenregistrée ; simulation exclusive ; défauts inchangés ; aucune adoption sans validation",
           "sources": sources, "comptes": counts, "bras": arms, "origines": detail, "jugement": verdict, "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {"bras": {k: {kk: v[kk] for kk in ("candidats", "transactions", "somme_r", "r_par_transaction", "ecart_type", "regularite",
                                                  "pire_periode", "probabilite_hasard", "portefeuille_30", "concordance_rapport")}
                        for k, v in arms.items()}, **verdict}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-hasard-v1", "kind": "result",
                                 **summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
