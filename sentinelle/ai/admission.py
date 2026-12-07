"""Admission crypto par crypto : élargir l'univers tradé sans diluer l'avantage de l'IA, et écart à l'objectif de 30 €.

Suite de ``hasard`` (#232) : passer de 8 à 15 cryptos d'un coup divisait par quatre le gain par transaction. Ici,
l'IA apprend sur les 15 cryptos, mais ne trade une crypto pendant une période de contrôle que si elle y a gagné
pendant les périodes de contrôle **précédentes** (somme des R de ses transactions sur cette crypto ≥ 0 ; une crypto
sans historique est admise). La règle n'utilise que des résultats connus avant le début de la période : elle est causale.

Bras (mêmes 12 origines, mêmes données que ``hasard``) :

- ``8|actuel`` : référence (#232) ;
- ``15|actuel`` : rappel (#232), sert aussi à vérifier la concordance ;
- ``15|admission`` : bras évalué ;
- ``15→8`` (descriptif) : modèle appris sur les 15 cryptos, transactions sur les 8 actuelles seulement ;
- ``8|admission`` (descriptif) : la même règle sur les 8 cryptos actuelles.

Mesures : celles de ``hasard`` (probabilité de hasard, régularité, R par transaction, portefeuille limité à 3
positions), plus un **portefeuille de 30 € en euros** : 3 positions au plus, chacune d'un tiers du capital réalisé
avec un plancher de 10 € (moins de positions si le capital ne le permet plus), gain d'une position = mise × R ×
distance relative au stop, frais et glissement compris dans R. On en tire le rendement hebdomadaire géométrique et le
drawdown maximal (sur le capital réalisé), comparés à l'objectif de +1,50 % par semaine et 10 % — à titre de repère,
jamais comme critère de choix.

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

from .hasard import SEED, UNIVERSES, after_redenomination, chance_probability, holdout_frame
from .labeling import non_overlapping
from .stabilite import LAST_MONTH, ORIGINS, _ms, holdout_fraction, load_series
from .trainer import build_dataset, train_walk_forward

TIMEFRAME = "4h"
CAPITAL = 30.0
FLOOR = 10.0  # plancher économique d'une position
SLOTS = 3
TARGET_WEEKLY = 0.015
TARGET_DD = 0.10
CONTROL_START = "2020-09-01"  # début de la première période de contrôle
CONTROL_END = ORIGINS[-1]


def origin_frames(cand: pd.DataFrame, end_ms: int) -> dict:
    """Une origine : transactions retenues par l'IA (avec crypto, espérance, distance au stop) et situations proposées."""
    sub = cand[cand["decision_ts"] < end_ms].reset_index(drop=True)
    frac, _ = holdout_fraction(sub["decision_ts"].to_numpy(), end_ms)
    empty = pd.DataFrame(columns=["symbol", "decision_ts", "exit_ts", "er", "outcome_r", "risk_frac"])
    out = {"origine": pd.Timestamp(end_ms, unit="ms").strftime("%Y-%m-%d"), "pool": empty, "ai": empty, "n_rapport": 0}
    if not 0 < frac < 1:
        return {**out, "verdict": "aucune situation au contrôle"}
    res = train_walk_forward(sub, TIMEFRAME, holdout_frac=frac, with_importance=False)
    if res.eval_model is None or res.holdout_start is None:
        return {**out, "verdict": res.verdict}
    hold = holdout_frame(sub, res.holdout_start)
    _, er = res.eval_model.predict(hold)
    hold = hold.assign(er=er, risk_frac=(hold["entry_ref"] - hold["stop"]) / hold["entry_ref"])
    take = non_overlapping(hold, er >= res.report["threshold"])
    cols = ["symbol", "decision_ts", "exit_ts", "er", "outcome_r", "risk_frac"]
    return {**out, "verdict": res.verdict, "pool": hold[cols].reset_index(drop=True), "ai": hold.loc[take, cols].reset_index(drop=True),
            "n_rapport": int(res.report["holdout"]["model"]["n"])}


def admitted(previous: list[pd.DataFrame], symbols) -> set:
    """Cryptos admises : somme des R de l'IA sur la crypto pendant les périodes de contrôle précédentes ≥ 0 (sans historique : admise)."""
    hist = pd.concat([p[["symbol", "outcome_r"]] for p in previous if len(p)], ignore_index=True) if previous else None
    sums = hist.groupby("symbol")["outcome_r"].sum() if hist is not None and len(hist) else pd.Series(dtype=float)
    return {s for s in symbols if float(sums.get(s, 0.0)) >= 0}


def capped_frame(trades: pd.DataFrame, max_positions: int = SLOTS) -> pd.DataFrame:
    """Transactions prises avec au plus `max_positions` positions ouvertes, priorité à la meilleure espérance."""
    order = trades.sort_values(["decision_ts", "er"], ascending=[True, False], kind="stable")
    open_exits: list[int] = []
    taken = []
    for idx, row in order.iterrows():
        open_exits = [x for x in open_exits if x > row["decision_ts"]]
        if len(open_exits) < max_positions:
            open_exits.append(int(row["exit_ts"]))
            taken.append(idx)
    return trades.loc[taken]


def euro_portfolio(trades: pd.DataFrame, start_ms: int, end_ms: int, capital: float = CAPITAL) -> dict:
    """Portefeuille de 30 € : 3 positions au plus, mise d'un tiers du capital réalisé, plancher de 10 € par position."""
    order = trades.sort_values(["decision_ts", "er"], ascending=[True, False], kind="stable")
    equity, peak, max_dd = capital, capital, 0.0
    open_pos: list[tuple[int, float, float]] = []  # (sortie, gain en euros, mise)
    n = 0

    def close_until(ts):
        nonlocal equity, peak, max_dd, open_pos
        for exit_ts in sorted({p[0] for p in open_pos if p[0] <= ts}):  # sorties simultanées comptées ensemble
            equity += sum(p[1] for p in open_pos if p[0] == exit_ts)
            peak = max(peak, equity)
            max_dd = max(max_dd, 1 - equity / peak)
        open_pos = [p for p in open_pos if p[0] > ts]

    for _, row in order.iterrows():
        close_until(int(row["decision_ts"]))
        free = equity - sum(p[2] for p in open_pos)  # jamais plus engagé que le capital réalisé
        stake = min(max(FLOOR, equity / SLOTS), free)
        if len(open_pos) < SLOTS and stake >= FLOOR - 1e-9:
            open_pos.append((int(row["exit_ts"]), stake * float(row["outcome_r"]) * float(row["risk_frac"]), stake))
            n += 1
    close_until(np.iinfo(np.int64).max)
    weeks = (end_ms - start_ms) / (7 * 86_400_000)
    weekly = (equity / capital) ** (1 / weeks) - 1 if equity > 0 else -1.0
    return {"transactions": n, "capital_final": round(equity, 4), "semaines": round(weeks, 1), "rendement_hebdomadaire": weekly,
            "drawdown_max": max_dd, "objectif_hebdomadaire": TARGET_WEEKLY, "objectif_drawdown": TARGET_DD,
            "objectif_atteint": bool(weekly >= TARGET_WEEKLY and max_dd <= TARGET_DD)}


def arm(origins: list[dict], symbols, admission: bool) -> dict:
    """Applique l'univers tradable et, le cas échéant, l'admission ; renvoie le résumé du bras."""
    symbols = set(symbols)
    chosen, pools, history, n_admis = [], [], [], []
    for o in origins:
        ai = o["ai"][o["ai"]["symbol"].isin(symbols)]
        allowed = admitted(history, symbols) if admission else symbols
        history.append(ai)  # l'historique d'une crypto compte même quand elle n'est pas admise (résultat observable sans la trader)
        chosen.append(ai[ai["symbol"].isin(allowed)].reset_index(drop=True))
        pools.append(o["pool"][o["pool"]["symbol"].isin(symbols)])
        n_admis.append(len(allowed & set(o["pool"]["symbol"])))
    sums = np.array([float(c["outcome_r"].sum()) for c in chosen])
    capped = [capped_frame(c) for c in chosen]
    capped_sums = np.array([float(c["outcome_r"].sum()) for c in capped])
    n = int(sum(len(c) for c in chosen))
    sd = float(sums.std(ddof=1))
    every = pd.concat([c for c in chosen if len(c)], ignore_index=True) if any(len(c) for c in chosen) else chosen[0]
    return {"transactions": n, "somme_r": float(sums.sum()), "r_par_transaction": float(sums.sum() / n) if n else None,
            "r_par_periode": sums.round(3).tolist(), "ecart_type": sd, "regularite": float(sums.mean() / sd) if sd else None,
            "periodes_positives": int((sums > 0).sum()), "pire_periode": float(sums.min()),
            "probabilite_hasard": chance_probability([{"pool": p["outcome_r"].tolist(), "ai": c["outcome_r"].tolist()}
                                                      for p, c in zip(pools, chosen)], seed=SEED),
            "portefeuille_30": {"transactions": int(sum(len(c) for c in capped)), "somme_r": float(capped_sums.sum()),
                                "pire_periode": float(capped_sums.min()), "periodes_positives": int((capped_sums > 0).sum())},
            "euros": euro_portfolio(every, _ms(CONTROL_START), _ms(CONTROL_END)),
            "cryptos_admises_par_periode": n_admis,
            "r_par_crypto": {s: round(float(v), 3) for s, v in every.groupby("symbol")["outcome_r"].sum().items()} if len(every) else {}}


def judge(arms: dict) -> dict:
    """Règle préenregistrée : 15|admission contre 8|actuel, toutes les conditions exigées."""
    a, ref = arms["15|admission"], arms["8|actuel"]

    def ok(*xs):
        return all(x is not None for x in xs)

    D = {"D1": ok(a["probabilite_hasard"], ref["probabilite_hasard"]) and a["probabilite_hasard"] < ref["probabilite_hasard"],
         "D2": ok(a["regularite"], ref["regularite"]) and a["regularite"] >= ref["regularite"],
         "D3": ok(a["r_par_transaction"], ref["r_par_transaction"]) and a["r_par_transaction"] >= ref["r_par_transaction"] - 0.02,
         "D4": a["portefeuille_30"]["somme_r"] >= ref["portefeuille_30"]["somme_r"]}
    return {"criteres": D, "decision": "admission favorable" if all(D.values()) else "admission non démontrée"}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Admission crypto par crypto et écart à l'objectif de 30 € (préenregistré ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h")
    ap.add_argument("--out", default="research/scalp-v1/ia-admission-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    series = {}
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        for sym, first in UNIVERSES["15"].items():
            df, _ = load_series(sym, first, LAST_MONTH, args.cache, client)
            series[sym] = after_redenomination(df)
    runs, concordance = {}, {}
    for uni in ("8", "15"):
        cand, _ = build_dataset({s: series[s] for s in UNIVERSES[uni]}, TIMEFRAME)
        runs[uni] = [origin_frames(cand, _ms(day)) for day in ORIGINS]
        concordance[uni] = all(len(o["ai"]) == o["n_rapport"] for o in runs[uni])
    core, wide = list(UNIVERSES["8"]), list(UNIVERSES["15"])
    arms = {"8|actuel": arm(runs["8"], core, False), "15|actuel": arm(runs["15"], wide, False),
            "15|admission": arm(runs["15"], wide, True), "15→8": arm(runs["15"], core, False), "8|admission": arm(runs["8"], core, True)}
    verdict = judge(arms)
    out = {"schema": "ia-admission-v1", "status": "mesure préenregistrée ; simulation exclusive ; défauts inchangés ; aucune adoption sans validation",
           "concordance_rapport": concordance, "bras": arms,
           "origines": {uni: [{"origine": o["origine"], "verdict": o["verdict"], "n": len(o["ai"]), "proposees": len(o["pool"])} for o in runs[uni]]
                        for uni in runs},
           "jugement": verdict, "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    keys = ("transactions", "somme_r", "r_par_transaction", "regularite", "pire_periode", "probabilite_hasard", "portefeuille_30", "euros")
    summary = {"concordance_rapport": concordance, "bras": {k: {kk: v[kk] for kk in keys} for k, v in arms.items()}, **verdict}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-admission-v1", "kind": "result",
                                 **summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
