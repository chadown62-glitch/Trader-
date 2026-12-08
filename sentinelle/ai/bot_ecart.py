"""D'où vient l'écart entre le modèle étudié et le bot fictif ? Chaque contrainte du bot levée seule (mesure ia-ecart-v1).

Les mesures #232 à #238 portent sur les transactions du modèle : 5 stratégies, sans garde-fous, 781 transactions et
+94,4 R sur les 12 périodes de contrôle. Le bot fictif réglé par défaut (ia-bot-v1, #240), rejoué sur les mêmes
périodes, ne fait que 355 entrées et +27,9 R : 30 → 35,96 € en 6 ans avec reprise semestrielle.

Cette mesure **descriptive** rejoue le même bot (même moteur, mêmes périodes, mêmes modèles) en ne changeant qu'une
chose à la fois :

- E0 : le bot par défaut (doit reproduire ia-bot-v1 à l'identique) ;
- E1 : 5 stratégies au lieu de 2 (modèles réentraînés sur les 5) ;
- E2 : pleine taille même quand le modèle n'est pas validé (au lieu de la demi-taille « à l'essai ») ;
- E3 : sans le filtre de climat BTC (achats permis quand le BTC est sous ses moyennes de fond) ;
- E4 : capital de 1 000 au lieu de 30 (le minimum de 5 USDT par ordre ne bloque plus rien) ;
- E5 : sans frais, sans glissement et sans coût de change à l'exécution (modèles inchangés) ;
- E6 : E1 + E2 + E3 + E4 ensemble, frais conservés : le bot le plus proche du modèle étudié.

Ce n'est **pas** une recherche de réglage : aucune variante n'est candidate, les défauts ne changent pas, et toutes les
données de contrôle ont déjà servi. Un levier retenu par le propriétaire devrait être préenregistré à part et observé en
argent fictif avant toute adoption.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx

from ..config import DEFAULT_SETTINGS
from . import bot_reel as B
from .hasard import after_redenomination
from .stabilite import LAST_MONTH, ORIGINS, SYMBOLS, _ms, load_series
from .trainer import build_dataset

VARIANTS: dict[str, tuple[str, dict]] = {
    "E0": ("bot par défaut (ia-bot-v1)", {}),
    "E1": ("5 stratégies au lieu de 2", {"strategies": "toutes"}),
    "E2": ("pleine taille même sans modèle validé", {"pleine_taille": True}),
    "E3": ("sans filtre de climat BTC", {"regime_filter": False}),
    "E4": ("capital de 1 000 au lieu de 30", {"initial": 1000.0}),
    "E5": ("sans frais, glissement ni change à l'exécution", {"sans_frais": True}),
    "E6": ("E1 + E2 + E3 + E4 (frais conservés)",
           {"strategies": "toutes", "pleine_taille": True, "regime_filter": False, "initial": 1000.0}),
}


def variant_settings(levers: dict) -> dict:
    """Réglages du bot (``bot_reel.bot_settings``) avec les seuls leviers demandés."""
    s = B.bot_settings()
    if levers.get("strategies") == "toutes":
        s["ai"]["strategies"] = {name: True for name in s["ai"]["strategies"]}
    if "regime_filter" in levers:
        s["ai"]["regime_filter"] = bool(levers["regime_filter"])
    if levers.get("sans_frais"):
        s["paper"]["fee_rate"] = 0.0
        s["paper"]["slippage_bps"] = 0.0
        s["portfolio"]["fx_cost_bps"] = 0.0
    return s


def model_key(levers: dict) -> tuple[str, ...]:
    """Les modèles ne dépendent que des stratégies (dans l'ordre des réglages, comme le bot) : ils sont entraînés
    avec les coûts par défaut, même pour E5."""
    return tuple(B.enabled(variant_settings(levers)))


def period_mode(settings: dict, model, verdict: str, full_size: bool) -> tuple[dict, str]:
    """Comme ``bot_reel.period_mode`` ; avec ``full_size``, un modèle non validé est utilisé à pleine taille."""
    if full_size and model is not None:
        return settings, "modèle à pleine taille"
    return B.period_mode(settings, model, verdict)


def run_variant(series: dict, models: list[dict], levers: dict) -> list[dict]:
    """Les périodes enchaînées d'une variante. ``models`` : une entrée par origine (model, start, end, verdict)."""
    settings = variant_settings(levers)
    equity = float(levers.get("initial", B.INITIAL))
    periods = []
    for m in models:
        cfg, mode = period_mode(settings, m["model"], m["verdict"], bool(levers.get("pleine_taille")))
        r = B.run_period(series, m["model"], m["start"], m["end"], cfg, equity)
        periods.append({"origine": m["origine"], "verdict": m["verdict"], "mode": mode, "start": int(r["start"]),
                        "end": int(r["end"]), "equity": r["equity"], **{k: r[k] for k in B.PERIOD_FIELDS}})
        equity = float(r["final_equity"])
    return periods


def totals(periods: list[dict], initial: float) -> dict:
    out = {"entrees": sum(p["agent_stats"].get("entries", 0) for p in periods),
           "transactions_closes": sum((p["metrics"] or {}).get("n", 0) for p in periods),
           "somme_r": sum((p["metrics"] or {}).get("sum_r", 0.0) or 0.0 for p in periods),
           "frais": sum(p["fees_paid"] for p in periods), "refus": {}}
    out["frais_en_part_du_capital_initial"] = out["frais"] / initial
    for p in periods:
        for k, v in (p["refusal_reasons"] or {}).items():
            out["refus"][k] = out["refus"].get(k, 0) + v
    return out


def summarize(periods: list[dict], levers: dict, max_drawdown: float) -> dict:
    initial = float(levers.get("initial", B.INITIAL))
    return {"chemins": B.chain(periods, initial=initial, max_drawdown=max_drawdown), "totaux": totals(periods, initial),
            "modes": [p["mode"] for p in periods]}


def compare(results: dict[str, dict], ref: str = "E0") -> dict[str, dict]:
    """Écarts à la référence (lecture « reprise semestrielle »), en points de rendement annuel et en Calmar."""
    base = results[ref]["chemins"]["reprise_semestrielle"]
    base_t = results[ref]["totaux"]
    out = {}
    for name, res in results.items():
        r, t = res["chemins"]["reprise_semestrielle"], res["totaux"]
        calmar = None if r["calmar"] is None or base["calmar"] is None else r["calmar"] - base["calmar"]
        out[name] = {"rendement_annuel": r["rendement_annuel"] - base["rendement_annuel"],
                     "drawdown_max": r["drawdown_max"] - base["drawdown_max"], "calmar": calmar,
                     "entrees": t["entrees"] - base_t["entrees"], "somme_r": t["somme_r"] - base_t["somme_r"]}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Écart modèle étudié / bot fictif : chaque contrainte levée seule (descriptif ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h")
    ap.add_argument("--out", default="research/scalp-v1/ia-ecart-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        series = {s: after_redenomination(load_series(s, first, LAST_MONTH, args.cache, client)[0]) for s, first in SYMBOLS.items()}
    paper = DEFAULT_SETTINGS["paper"]
    model_sets: dict[tuple[str, ...], list[dict]] = {}
    for _name, levers in VARIANTS.values():
        key = model_key(levers)
        if key in model_sets:
            continue
        train = variant_settings({"strategies": levers.get("strategies")} if levers.get("strategies") else {})
        cand, _ = build_dataset(series, B.TIMEFRAME, list(key), paper["fee_rate"], paper["slippage_bps"] / 10_000)
        models = []
        for day in ORIGINS:
            end = _ms(day)
            model, start, verdict = B.origin_model(cand, end, train)
            models.append({"origine": day, "model": model, "start": start, "end": end, "verdict": verdict})
        model_sets[key] = models
        print("modèles", key, [m["verdict"] for m in models], flush=True)
    max_dd = DEFAULT_SETTINGS["risk"]["max_drawdown"]
    results, details = {}, {}
    for code, (label, levers) in VARIANTS.items():
        periods = run_variant(series, model_sets[model_key(levers)], levers)
        results[code] = {"libelle": label, "leviers": levers, **summarize(periods, levers, max_dd)}
        details[code] = [{k: v for k, v in p.items() if k != "equity"} for p in periods]
        r = results[code]["chemins"]["reprise_semestrielle"]
        print(code, label, round(r["capital_final"], 2), f"{r['rendement_annuel']*100:+.2f} %/an",
              f"DD {r['drawdown_max']*100:.1f} %", results[code]["totaux"]["entrees"], "entrées", flush=True)
    ecarts = compare(results)
    out = {"schema": "ia-ecart-v1", "status": "mesure descriptive préenregistrée ; simulation exclusive ; défauts inchangés ; aucune variante candidate",
           "variantes": results, "ecarts_a_E0": ecarts, "periodes": details, "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {"variantes": {c: {"libelle": v["libelle"], "chemins": v["chemins"],
                                 "totaux": {k: v["totaux"][k] for k in ("entrees", "transactions_closes", "somme_r", "frais")}}
                             for c, v in results.items()}, "ecarts_a_E0": ecarts}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-ecart-v1", "kind": "result", **summary},
                                ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
