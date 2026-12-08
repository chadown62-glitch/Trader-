"""Plusieurs bots équilibrés en risque contre un bot unique : rapport rendement / drawdown des transactions de l'IA.

Idée transmise par le propriétaire le 8 décembre 2026 (entretien filmé avec un concepteur de bots de trading) :
un bot unique ne suffit pas, car une stratégie ne convient qu'à une phase de marché ; il vaut mieux plusieurs bots,
un par type de marché (tendance, cassure, contrariant…), **équilibrés en termes de risques**. Selon lui, 10 à 15 % par
an place déjà parmi les 10 % des meilleurs traders.

#234 a montré que le verrou de l'objectif est le drawdown : l'IA actuelle gagne environ +0,25 % par semaine, mais avec
54 % de drawdown à 30 €. On mesure donc le **rapport rendement annuel / drawdown maximal** (ratio de Calmar), qui ne
dépend presque pas de la taille des positions, sur les transactions de l'IA actuelle (8 cryptos, 12 contrôles de 6 mois,
mêmes données que #232 et #234).

Les cinq stratégies de l'IA (cassure, repli, retour à la moyenne, élan, suivi de tendance) jouent le rôle des cinq bots.

- ``A0`` bot unique, actuel : 3 positions au plus, mise d'un tiers du capital ;
- ``A1`` bot unique, risque équilibré : 3 positions au plus, chaque transaction risque 1 % du capital
  (mise = 1 % du capital / distance relative au stop) ;
- ``A2`` cinq bots, risque équilibré : une position au plus par stratégie (5 au total), risque de 1 % par transaction.

Dans les trois cas, le portefeuille n'engage jamais plus que son capital. Le capital de départ vaut 1 : aucune règle de
plancher. On publie le capital minimal pour que la mise médiane atteigne le plancher de 10 €.

Simulation exclusive ; défauts inchangés ; aucune adoption sans validation du propriétaire.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from .hasard import UNIVERSES, after_redenomination, holdout_frame
from .labeling import non_overlapping
from .stabilite import LAST_MONTH, ORIGINS, _ms, holdout_fraction, load_series
from .trainer import build_dataset, train_walk_forward

TIMEFRAME = "4h"
RISK = 0.01
CONTROL_START = "2020-09-01"
CONTROL_END = ORIGINS[-1]
FLOOR = 10.0
WEEKS_PER_YEAR = 365.25 / 7
OBJECTIVE_CALMAR = ((1.015 ** WEEKS_PER_YEAR) - 1) / 0.10  # +1,50 % par semaine avec 10 % de drawdown
PRO_CALMAR = (0.10 / 0.10, 0.15 / 0.10)  # 10 à 15 % par an avec 10 % de drawdown (repère de la vidéo)
COLS = ["symbol", "strategy", "decision_ts", "exit_ts", "er", "outcome_r", "risk_frac"]
ARMS = {"A0": {"sizing": "tiers", "slots": 3, "per_strategy": False},
        "A1": {"sizing": "risque", "slots": 3, "per_strategy": False},
        "A2": {"sizing": "risque", "slots": 5, "per_strategy": True}}


def origin_trades(cand: pd.DataFrame, end_ms: int) -> dict:
    """Une origine : transactions retenues par l'IA avec leur stratégie et leur distance relative au stop."""
    sub = cand[cand["decision_ts"] < end_ms].reset_index(drop=True)
    frac, _ = holdout_fraction(sub["decision_ts"].to_numpy(), end_ms)
    out = {"origine": pd.Timestamp(end_ms, unit="ms").strftime("%Y-%m-%d"), "ai": pd.DataFrame(columns=COLS), "n_rapport": 0}
    if not 0 < frac < 1:
        return {**out, "verdict": "aucune situation au contrôle"}
    res = train_walk_forward(sub, TIMEFRAME, holdout_frac=frac, with_importance=False)
    if res.eval_model is None or res.holdout_start is None:
        return {**out, "verdict": res.verdict}
    hold = holdout_frame(sub, res.holdout_start)
    _, er = res.eval_model.predict(hold)
    hold = hold.assign(er=er, risk_frac=(hold["entry_ref"] - hold["stop"]) / hold["entry_ref"])
    take = non_overlapping(hold, er >= res.report["threshold"])
    return {**out, "verdict": res.verdict, "ai": hold.loc[take, COLS].reset_index(drop=True),
            "n_rapport": int(res.report["holdout"]["model"]["n"])}


def simulate(trades: pd.DataFrame, start_ms: int, end_ms: int, sizing: str, slots: int, per_strategy: bool,
             risk: float = RISK) -> dict:
    """Portefeuille de capital 1 ; drawdown sur le capital réalisé (sorties simultanées comptées ensemble)."""
    if sizing not in ("tiers", "risque"):
        raise ValueError(f"mise inconnue : {sizing}")
    order = trades.sort_values(["decision_ts", "er"], ascending=[True, False], kind="stable")
    equity, peak, max_dd = 1.0, 1.0, 0.0
    open_pos: list[tuple[int, float, float, str]] = []  # (sortie, gain, mise, stratégie)
    fractions = []

    def close_until(ts):
        nonlocal equity, peak, max_dd, open_pos
        for exit_ts in sorted({p[0] for p in open_pos if p[0] <= ts}):
            equity += sum(p[1] for p in open_pos if p[0] == exit_ts)
            peak = max(peak, equity)
            max_dd = max(max_dd, 1 - equity / peak)
        open_pos = [p for p in open_pos if p[0] > ts]

    for _, row in order.iterrows():
        close_until(int(row["decision_ts"]))
        if len(open_pos) >= slots or (per_strategy and any(p[3] == row["strategy"] for p in open_pos)):
            continue
        free = equity - sum(p[2] for p in open_pos)
        want = equity / 3 if sizing == "tiers" else equity * risk / float(row["risk_frac"])
        stake = min(want, free)
        if stake <= 1e-12:
            continue
        fractions.append(stake / equity)
        open_pos.append((int(row["exit_ts"]), stake * float(row["outcome_r"]) * float(row["risk_frac"]), stake, row["strategy"]))
    close_until(np.iinfo(np.int64).max)
    weeks = (end_ms - start_ms) / (7 * 86_400_000)
    annual = equity ** (WEEKS_PER_YEAR / weeks) - 1 if equity > 0 else -1.0
    median_frac = float(np.median(fractions)) if fractions else None
    return {"transactions": len(fractions), "multiple_final": equity, "rendement_hebdomadaire": equity ** (1 / weeks) - 1 if equity > 0 else -1.0,
            "rendement_annuel": annual, "drawdown_max": max_dd, "calmar": annual / max_dd if max_dd > 0 else None,
            "mise_mediane": median_frac, "capital_minimal_plancher": FLOOR / median_frac if median_frac else None}


def by_strategy(trades: pd.DataFrame) -> dict:
    g = trades.groupby("strategy")["outcome_r"]
    return {s: {"transactions": int(g.size()[s]), "somme_r": round(float(g.sum()[s]), 3), "r_par_transaction": round(float(g.mean()[s]), 4)}
            for s in g.size().index}


def judge(arms: dict) -> dict:
    """Règle préenregistrée : A2 (cinq bots équilibrés en risque) contre A0 (bot unique actuel)."""
    a0, a2 = arms["A0"], arms["A2"]
    m1 = a0["calmar"] is not None and a2["calmar"] is not None and a0["calmar"] > 0 and a2["calmar"] >= 1.25 * a0["calmar"]
    m2 = a2["rendement_annuel"] > 0
    return {"criteres": {"M1": bool(m1), "M2": bool(m2)},
            "decision": "plusieurs bots favorables" if m1 and m2 else "avantage de plusieurs bots non démontré"}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Plusieurs bots équilibrés en risque contre un bot unique (préenregistré ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h")
    ap.add_argument("--out", default="research/scalp-v1/ia-multibots-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        series = {s: after_redenomination(load_series(s, first, LAST_MONTH, args.cache, client)[0]) for s, first in UNIVERSES["8"].items()}
    cand, _ = build_dataset(series, TIMEFRAME)
    runs = [origin_trades(cand, _ms(day)) for day in ORIGINS]
    trades = pd.concat([o["ai"] for o in runs if len(o["ai"])], ignore_index=True)
    concordance = {"rapport": all(len(o["ai"]) == o["n_rapport"] for o in runs), "transactions": int(len(trades)),
                   "somme_r": float(trades["outcome_r"].sum())}
    start, end = _ms(CONTROL_START), _ms(CONTROL_END)
    arms = {k: simulate(trades, start, end, **cfg) for k, cfg in ARMS.items()}
    verdict = judge(arms)
    reperes = {"calmar_objectif": OBJECTIVE_CALMAR, "calmar_pro_10_15_pct_par_an_drawdown_10_pct": list(PRO_CALMAR)}
    out = {"schema": "ia-multibots-v1", "status": "mesure préenregistrée ; simulation exclusive ; défauts inchangés ; aucune adoption sans validation",
           "concordance": concordance, "par_strategie": by_strategy(trades), "bras": arms, "reperes": reperes, "jugement": verdict,
           "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {"concordance": concordance, "bras": arms, "reperes": reperes, **verdict}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-multibots-v1", "kind": "result",
                                 **summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
