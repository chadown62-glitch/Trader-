"""Abstention par régime de marché sur les transactions de l'IA (mesure ia-regimes-v1).

#232 et #234 ont montré que l'IA gagne surtout pendant 3 périodes haussières sur 12 et ne gagne pas ailleurs. #236 a
montré qu'une mise équilibrée en risque (1 % du capital par transaction) améliore le rapport rendement / drawdown
(Calmar 0,286 contre 0,216), sans s'approcher du repère d'un bon professionnel (1 à 1,5).

On teste ici si **ne pas ouvrir de nouvelle position quand le régime du marché est défavorable** améliore ce rapport.
Les quatre règles sont celles du registre (C030, #156, ``sentinelle.scalp.regimes``), fixées a priori et reprises
**sans aucun changement de paramètre** :

- A1 BTC en range : rendement d'efficacité de Kaufman du BTC sur 30 jours ≤ 0,3 ;
- A2 BTC en tendance baissière : efficacité > 0,3 et BTC sous son niveau d'il y a 30 jours ;
- A3 volatilité réalisée du BTC sur 20 jours dans le tercile haut de son historique connu ;
- A4 corrélation moyenne des autres cryptos avec le BTC dans le tercile haut, et BTC en baisse sur 30 jours.

Les régimes sont calculés à la clôture quotidienne (UTC) des 8 cryptos de l'IA, reconstituée à partir des bougies de 4 h.
Une décision prise le jour d utilise le régime de la veille (d − 1), entièrement connu à ce moment. Une position déjà
ouverte suit ses propres sorties : la règle bloque seulement les nouvelles entrées.

Chaque règle est comparée :
- au portefeuille sans abstention (``R0`` : mise équilibrée de #236, 3 positions au plus) ;
- à son témoin : le même masque décalé circulairement d'un an, qui garde la part et la durée des abstentions mais rompt
  leur calendrier (même témoin que #156).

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

from ..scalp import regimes as RG
from .hasard import UNIVERSES, after_redenomination
from .multibots import CONTROL_END, CONTROL_START, TIMEFRAME, origin_trades, simulate
from .stabilite import LAST_MONTH, ORIGINS, _ms, load_series
from .trainer import build_dataset

SIZING = {"sizing": "risque", "slots": 3, "per_strategy": False}  # A1 de ia-multibots-v1 (#236)
DESCRIPTIVE_SIZING = {"sizing": "tiers", "slots": 3, "per_strategy": False}  # A0, bot unique actuel
WINDOWS = (("2020-09-01", "2022-09-01"), ("2022-09-01", "2024-09-01"), ("2024-09-01", CONTROL_END))
CALMAR_FACTOR = 1.25


def daily_close(series: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Clôture quotidienne (UTC) de chaque crypto : celle de la dernière bougie de 4 h ouverte dans la journée.
    Colonnes au format « BTCUSDT » ; grille quotidienne continue (jour sans bougie : valeur manquante)."""
    cols = {}
    for sym, df in series.items():
        day = pd.to_datetime(df["ts"], unit="ms").dt.floor("D")
        cols[sym.replace("/", "")] = df.groupby(day.to_numpy())["close"].last()
    c = pd.DataFrame(cols).sort_index()
    return c.reindex(pd.date_range(c.index[0], c.index[-1], freq="D")).astype(float)


def daily_masks(close: pd.DataFrame) -> dict[str, pd.Series]:
    """Les quatre règles C030 (vrai = pas de nouvelle entrée le lendemain) ; régime inconnu : pas d'abstention."""
    g = RG.regimes(close, close.notna())
    return {name: mask.fillna(False).astype(bool) for name, mask in RG.rules(g).items()}


def blocked(trades: pd.DataFrame, mask: pd.Series) -> np.ndarray:
    """Vrai pour une décision prise un jour dont la veille est en abstention (régime connu à la clôture de la veille)."""
    day = pd.to_datetime(trades["decision_ts"].astype("int64"), unit="ms").dt.floor("D") - pd.Timedelta(days=1)
    return mask.astype(bool).reindex(day.to_numpy(), fill_value=False).to_numpy(dtype=bool)


def portfolios(trades: pd.DataFrame, masks: dict[str, pd.Series], start_ms: int, end_ms: int, sizing: dict) -> dict:
    """R0 sans abstention, puis chaque règle et son témoin décalé d'un an."""
    out = {"R0": simulate(trades, start_ms, end_ms, **sizing)}
    for name, mask in masks.items():
        for key, m in ((name, mask), (f"témoin {name}", RG.shifted(mask))):
            drop = blocked(trades, m)
            out[key] = {**simulate(trades[~drop], start_ms, end_ms, **sizing), "part_retiree": float(drop.mean()) if len(drop) else 0.0,
                        "r_retire": float(trades.loc[drop, "outcome_r"].sum())}
    return out


def by_window(trades: pd.DataFrame, masks: dict[str, pd.Series], sizing: dict) -> list[dict]:
    """Les mêmes portefeuilles sur trois fenêtres de deux ans (décisions prises dans la fenêtre)."""
    rows = []
    for first, last in WINDOWS:
        a, b = _ms(first), _ms(last)
        inside = trades[(trades["decision_ts"] >= a) & (trades["decision_ts"] < b)]
        rows.append({"fenetre": [first, last], **portfolios(inside, masks, a, b, sizing)})
    return rows


def _better(x, y) -> bool:
    return x is not None and y is not None and x > y


def judge(whole: dict, windows: list[dict], rules: list[str]) -> dict:
    """Règle préenregistrée : une règle est favorable si N1 à N4 sont tous vrais."""
    r0 = whole["R0"]
    crit, favourable = {}, []
    for name in rules:
        x, t = whole[name], whole[f"témoin {name}"]
        n1 = r0["calmar"] is not None and r0["calmar"] > 0 and x["calmar"] is not None and x["calmar"] >= CALMAR_FACTOR * r0["calmar"]
        n2 = _better(x["calmar"], t["calmar"])
        n3 = sum(w[name]["drawdown_max"] <= w["R0"]["drawdown_max"] for w in windows) >= 2
        n4 = x["rendement_annuel"] > 0
        crit[name] = {"N1": bool(n1), "N2": bool(n2), "N3": bool(n3), "N4": bool(n4)}
        if n1 and n2 and n3 and n4:
            favourable.append(name)
    decision = ("abstention par régime favorable : " + ", ".join(favourable)) if favourable else "abstention par régime non démontrée"
    return {"criteres": crit, "regles_favorables": favourable, "decision": decision}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Abstention par régime de marché sur les transactions de l'IA (préenregistré ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h")
    ap.add_argument("--out", default="research/scalp-v1/ia-regimes-v1.json")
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
    masks = daily_masks(daily_close(series))
    start, end = _ms(CONTROL_START), _ms(CONTROL_END)
    span = slice(pd.Timestamp(CONTROL_START), pd.Timestamp(CONTROL_END) - pd.Timedelta(days=1))
    whole = portfolios(trades, masks, start, end, SIZING)
    windows = by_window(trades, masks, SIZING)
    verdict = judge(whole, windows, list(masks))
    out = {"schema": "ia-regimes-v1", "status": "mesure préenregistrée ; simulation exclusive ; défauts inchangés ; aucune adoption sans validation",
           "concordance": concordance, "part_jours_abstention": {k: round(float(m.loc[span].mean()), 4) for k, m in masks.items()},
           "mise_equilibree": whole, "fenetres": windows, "jugement": verdict,
           "descriptif_mise_d_un_tiers": portfolios(trades, masks, start, end, DESCRIPTIVE_SIZING), "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {"concordance": concordance, "part_jours_abstention": out["part_jours_abstention"],
               "mise_equilibree": {k: {f: v[f] for f in ("transactions", "rendement_annuel", "drawdown_max", "calmar")} for k, v in whole.items()},
               "drawdown_par_fenetre": [{k: v["drawdown_max"] for k, v in w.items() if k != "fenetre"} for w in windows], **verdict}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-regimes-v1", "kind": "result",
                                 **summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
