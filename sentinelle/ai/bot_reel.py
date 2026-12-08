"""Le bot fictif tel qu'il est réglé, rejoué sur les 12 périodes de contrôle avec 30 € (mesure ia-bot-v1).

Les mesures #232 à #238 portent sur les **transactions du modèle** : toutes les stratégies, sans les garde-fous du bot.
Le bot fictif, lui, applique ses réglages par défaut (``config.DEFAULT_SETTINGS``) :
- 2 stratégies actives sur 5 (suivi de tendance et cassure) ;
- pas d'achat quand le BTC est baissier (sous ses moyennes de 50 et 200 jours) ;
- risque de 0,5 % du capital par position, porté au minimum de la plateforme (5 USDT) si le risque reste sous 1 % ;
- 3 positions au plus, 60 % d'exposition au plus, 30 % par crypto ;
- limites de perte par jour (2 %) et par semaine (5 %), pause après 4 pertes d'affilée, délai après une perte ;
- **arrêt de sécurité définitif à 10 % de baisse depuis le plus haut** : seule une reprise manuelle le lève.

On rejoue ce bot avec son propre moteur (``backtest.engine.run_backtest`` : même agent, même gestionnaire de risque,
même courtier simulé, exécution à l'ouverture de la bougie suivante) sur les 12 périodes de contrôle de 6 mois
(septembre 2020 → août 2026). Pour chaque période, le modèle est entraîné comme le fait l'application (stratégies
actives, réglages de l'IA) sur les seules données antérieures, puis évalué sur les 6 mois suivants. Comme en argent
fictif, le modèle n'est utilisé à pleine taille que s'il est validé ; sinon il est « à l'essai » (taille réduite de
moitié) ; sans modèle, le bot explore tous les signaux à taille réduite. Le capital final d'une période est le capital
initial de la suivante ; on part de 30.

Deux lectures du même calcul :
- ``reprise semestrielle`` : à chaque période, un nouveau départ lève l'arrêt de sécurité (comme une reprise manuelle
  tous les 6 mois, au moment du réentraînement) ;
- ``sans reprise`` : le bot reste arrêté après le premier arrêt de sécurité ; le capital est figé à la fin de la période
  où il survient (les positions ouvertes y terminent leur course).

Approximations déclarées : paires USDT à la place des paires USDC du bot (même prix à 0,1 % près, historique plus
long) ; coût de conversion en euros compté comme un frais (5 points de base par opération), sans risque de change ;
aucun calendrier macro (pas de pause autour des annonces) ; carnets non rejoués.

Simulation exclusive ; défauts inchangés ; aucune adoption sans validation du propriétaire.
"""

from __future__ import annotations

import argparse
import copy
import json
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from ..backtest.engine import run_backtest
from ..config import DEFAULT_SETTINGS, timeframe_ms
from .hasard import after_redenomination
from .stabilite import LAST_MONTH, ORIGINS, SYMBOLS, _ms, holdout_fraction, load_series
from .trainer import build_dataset, train_walk_forward

TIMEFRAME = "4h"
INITIAL = 30.0
WEEKS_PER_YEAR = 365.25 / 7
PERIOD_FIELDS = ("initial", "final_equity", "halted", "fees_paid", "open_positions", "agent_stats", "refusal_reasons", "metrics")


def bot_settings() -> dict:
    """Réglages par défaut du bot ; seules la cotation et la liste passent en USDT (historique plus long)."""
    s = copy.deepcopy(DEFAULT_SETTINGS)
    s["general"]["quote"] = "USDT"
    s["general"]["watchlist"] = list(SYMBOLS)
    return s


def enabled(settings: dict) -> list[str]:
    return [name for name, on in settings["ai"]["strategies"].items() if on]


def origin_model(cand: pd.DataFrame, end_ms: int, settings: dict):
    """Modèle d'une origine, entraîné comme l'application sur les données antérieures au contrôle de 6 mois."""
    sub = cand[cand["decision_ts"] < end_ms].reset_index(drop=True)
    frac, start = holdout_fraction(sub["decision_ts"].to_numpy(), end_ms)
    if not 0 < frac < 1:
        return None, start, "aucune situation au contrôle"
    ai = settings["ai"]
    res = train_walk_forward(sub, TIMEFRAME, holdout_frac=frac, min_edge=ai["min_edge_r"], rules_fallback=ai["rules_fallback"],
                             recipe=ai["recipe"], half_life_days=ai["half_life_days"], with_importance=False)
    return res.eval_model, int(res.holdout_start) if res.holdout_start is not None else start, res.verdict


def period_mode(settings: dict, model, verdict: str) -> tuple[dict, str]:
    """Mode du bot en argent fictif (agent.py) : modèle validé à pleine taille ; modèle non validé « à l'essai » ;
    sans modèle, « exploration » (tous les signaux). Hors validation, la taille est réduite (``exploration_risk_factor``).
    Le moteur de backtest traite tout modèle comme validé : la réduction passe donc par le risque par transaction."""
    if model is None:
        return settings, "exploration"  # run_backtest(exploration=True) applique lui-même la réduction
    if verdict == "validé":
        return settings, "modèle validé"
    cfg = copy.deepcopy(settings)
    cfg["risk"]["risk_per_trade"] = settings["risk"]["risk_per_trade"] * settings["ai"]["exploration_risk_factor"]
    return cfg, "modèle à l'essai"


def run_period(series: dict[str, pd.DataFrame], model, start_ms: int, end_ms: int, settings: dict, initial: float) -> dict:
    """Une période : le bot rejoué de ``start_ms`` à ``end_ms`` (historique antérieur pour les caractéristiques)."""
    tf = timeframe_ms(TIMEFRAME)
    hist = {s: df[df["ts"] < end_ms].reset_index(drop=True) for s, df in series.items()}
    extra = settings["portfolio"]["fx_cost_bps"] / 10_000
    return run_backtest(hist, TIMEFRAME, settings, model, start_ts=start_ms, end_ts=end_ms - tf, initial=initial,
                        exploration=model is None, extra_cost=extra, research_trace=True)


def _drawdown(values: np.ndarray) -> float:
    if len(values) == 0:
        return 0.0
    peak = np.maximum.accumulate(values)
    return float(np.max(1 - values / peak))


def _growth(first: float, last: float, start_ms: int, end_ms: int) -> dict:
    weeks = (end_ms - start_ms) / (7 * 86_400_000)
    mult = last / first
    weekly = mult ** (1 / weeks) - 1 if mult > 0 and weeks > 0 else -1.0
    annual = mult ** (WEEKS_PER_YEAR / weeks) - 1 if mult > 0 and weeks > 0 else -1.0
    return {"capital_final": last, "rendement_hebdomadaire": weekly, "rendement_annuel": annual}


def chain(periods: list[dict], initial: float = INITIAL, max_drawdown: float = 0.10) -> dict:
    """Lectures « reprise semestrielle » et « sans reprise » d'une suite de périodes enchaînées.

    Chaque période porte ``start``, ``end``, ``initial``, ``final_equity``, ``halted`` et ``equity`` ([ts, capital])."""
    if not periods:
        return {}
    start, end = periods[0]["start"], periods[-1]["end"]
    curve = np.concatenate([[p["initial"]] + [e[1] for e in p["equity"]] for p in periods]).astype(float)
    dd = _drawdown(curve)
    resumed = {**_growth(initial, periods[-1]["final_equity"], start, end), "drawdown_max": dd,
               "calmar": None, "periodes_arretees": sum(bool(p["halted"]) for p in periods)}
    if dd > 0:
        resumed["calmar"] = resumed["rendement_annuel"] / dd
    first = next((i for i, p in enumerate(periods) if p["halted"]), None)
    kept = periods if first is None else periods[: first + 1]
    curve_kept = np.concatenate([[p["initial"]] + [e[1] for e in p["equity"]] for p in kept]).astype(float)
    frozen = kept[-1]["final_equity"]
    no_resume = {**_growth(initial, frozen, start, end), "drawdown_max": _drawdown(curve_kept),
                 "premier_arret": None if first is None else {"periode": first, "debut": kept[-1]["start"]}}
    if first is not None:  # moment approché : première baisse de 10 % depuis le plus haut de la période
        p = periods[first]
        eq = np.array([p["initial"]] + [e[1] for e in p["equity"]], dtype=float)
        ts = [p["start"]] + [int(e[0]) for e in p["equity"]]
        hit = np.flatnonzero(1 - eq / np.maximum.accumulate(eq) >= max_drawdown)
        no_resume["premier_arret"]["vers"] = int(ts[hit[0]]) if len(hit) else None
    return {"reprise_semestrielle": resumed, "sans_reprise": no_resume}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Le bot fictif tel qu'il est réglé, rejoué sur 12 périodes de 6 mois avec 30 € (préenregistré ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h")
    ap.add_argument("--out", default="research/scalp-v1/ia-bot-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    settings = bot_settings()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        series = {s: after_redenomination(load_series(s, first, LAST_MONTH, args.cache, client)[0]) for s, first in SYMBOLS.items()}
    cand, _ = build_dataset(series, TIMEFRAME, enabled(settings), settings["paper"]["fee_rate"], settings["paper"]["slippage_bps"] / 10_000)
    periods, equity = [], INITIAL
    for day in ORIGINS:
        end = _ms(day)
        model, start, verdict = origin_model(cand, end, settings)
        cfg, mode = period_mode(settings, model, verdict)
        r = run_period(series, model, start, end, cfg, equity)
        periods.append({"origine": day, "verdict": verdict, "mode": mode, "start": int(r["start"]), "end": int(r["end"]),
                        "equity": r["equity"], **{k: r[k] for k in PERIOD_FIELDS}})
        equity = float(r["final_equity"])
        print(day, mode, round(r["initial"], 2), "→", round(equity, 2), "arrêt" if r["halted"] else "", flush=True)
    paths = chain(periods, max_drawdown=settings["risk"]["max_drawdown"])
    stats = {"entrees": sum(p["agent_stats"].get("entries", 0) for p in periods),
             "transactions_closes": sum((p["metrics"] or {}).get("n", 0) for p in periods),
             "somme_r": sum((p["metrics"] or {}).get("sum_r", 0.0) or 0.0 for p in periods),
             "frais": sum(p["fees_paid"] for p in periods), "refus": {}}
    for p in periods:
        for k, v in (p["refusal_reasons"] or {}).items():
            stats["refus"][k] = stats["refus"].get(k, 0) + v
    out = {"schema": "ia-bot-v1", "status": "mesure préenregistrée ; simulation exclusive ; défauts inchangés ; aucune adoption sans validation",
           "reglages": {"strategies": enabled(settings), "risque": settings["risk"], "regime_filter": settings["ai"]["regime_filter"],
                        "cotation": "USDT (à la place d'USDC)", "cout_de_change_par_operation": settings["portfolio"]["fx_cost_bps"] / 10_000},
           "chemins": paths, "totaux": stats,
           "periodes": [{k: v for k, v in p.items() if k != "equity"} for p in periods], "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {"chemins": paths, "totaux": stats,
               "periodes": [{"origine": p["origine"], "mode": p["mode"], "initial": p["initial"], "final": p["final_equity"],
                             "arret": p["halted"], "transactions": (p["metrics"] or {}).get("n", 0)} for p in periods]}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-bot-v1", "kind": "result", **summary},
                                ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
