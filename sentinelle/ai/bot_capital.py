"""Le bot fictif avec 30, 50 ou 70 € de départ, gains réinvestis : est-il rentable à coup sûr ? (mesure ia-capital-v1)

Question du propriétaire (message enregistré, nuit du 8 au 9 décembre 2026) : un budget de 70 € si l'IA est
« toujours rentable » ; 50 € au plus si elle reste trop volatile ; les gains sont réinvestis (intérêts composés).

On rejoue le bot réglé par défaut (``bot_reel`` / ``bot_ecart``, variante E0 : mêmes modèles, même moteur, mêmes 12
périodes de contrôle de 6 mois, septembre 2020 → août 2026) avec un capital de départ de 30, 50 puis 70. Le bot
réinvestit déjà ses gains : le risque de chaque position est une part du capital du moment. Le capital final d'une
période est le capital initial de la suivante (lecture « reprise semestrielle » : l'arrêt de sécurité est levé à chaque
période ; la lecture « sans reprise » est aussi donnée).

Mesures de régularité, sur la courbe de capital relevée chaque semaine :
- périodes de 6 mois terminées en perte, et la pire ;
- part des fenêtres glissantes de 26 et de 52 semaines terminées en perte, la pire et la meilleure ;
- plus grosse perte depuis un plus haut, en pourcentage et en euros ;
- volatilité annuelle des rendements hebdomadaires.

« Toujours rentable » est lu au sens le plus simple : **aucune** fenêtre glissante de 52 semaines en perte.

Mesure descriptive : simulation exclusive, défauts inchangés (le portefeuille fictif reste à 30 €, référence du
protocole champion / challenger), aucune décision d'argent réel. Toutes les données de contrôle ont déjà servi.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from ..config import DEFAULT_SETTINGS
from . import bot_ecart as E
from . import bot_reel as B
from .hasard import after_redenomination
from .stabilite import LAST_MONTH, ORIGINS, SYMBOLS, _ms, load_series
from .trainer import build_dataset

CAPITALS = (30.0, 50.0, 70.0)
WINDOWS_WEEKS = (26, 52)
TOO_SMALL = "Ordre trop petit pour la plateforme"
WEEK_MS = 7 * 86_400_000


def weekly_curve(periods: list[dict]) -> pd.Series:
    """Capital enchaîné des périodes (reprise semestrielle), relevé en fin de chaque semaine depuis le départ."""
    ts, eq = [], []
    for p in periods:
        ts.append(int(p["start"]))
        eq.append(float(p["initial"]))
        for t, v in p["equity"]:
            ts.append(int(t))
            eq.append(float(v))
    order = np.argsort(np.asarray(ts, dtype=np.int64), kind="stable")
    t, v = np.asarray(ts, dtype=np.int64)[order], np.asarray(eq, dtype=float)[order]
    grid = np.arange(t[0], t[-1] + 1, WEEK_MS, dtype=np.int64)  # même grille sous pandas 2 et 3
    last = np.searchsorted(t, grid, side="right") - 1  # dernier relevé à cette date (le plus récent s'il y en a deux)
    return pd.Series(v[last], index=pd.to_datetime(grid, unit="ms", utc=True))


def regularity(periods: list[dict]) -> dict:
    curve = weekly_curve(periods)
    values = curve.to_numpy(dtype=float)
    peak = np.maximum.accumulate(values)
    out = {"semaines": int(len(values)),
           "periodes_perdantes": int(sum(p["final_equity"] < p["initial"] for p in periods)),
           "pire_periode": float(min(p["final_equity"] / p["initial"] - 1 for p in periods)),
           "meilleure_periode": float(max(p["final_equity"] / p["initial"] - 1 for p in periods)),
           "perte_max_pct": float(np.max(1 - values / peak)) if len(values) else 0.0,
           "perte_max_euros": float(np.max(peak - values)) if len(values) else 0.0}
    weekly = pd.Series(values).pct_change().dropna()
    out["volatilite_annuelle"] = float(weekly.std(ddof=1) * np.sqrt(B.WEEKS_PER_YEAR)) if len(weekly) > 1 else 0.0
    for w in WINDOWS_WEEKS:
        r = (curve / curve.shift(w) - 1).dropna()
        out[f"fenetres_{w}_semaines"] = {"n": int(len(r)), "part_en_perte": float((r < 0).mean()) if len(r) else None,
                                         "pire": float(r.min()) if len(r) else None, "meilleure": float(r.max()) if len(r) else None}
    w52 = out["fenetres_52_semaines"]
    out["toujours_rentable_sur_52_semaines"] = bool(w52["n"] and w52["part_en_perte"] == 0)
    return out


def too_small(refusals: dict) -> int:
    return int(sum(v for k, v in refusals.items() if TOO_SMALL in k))


def measure(series: dict, models: list[dict], capital: float, max_drawdown: float) -> dict:
    levers = {"initial": float(capital)}
    periods = E.run_variant(series, models, levers)
    res = E.summarize(periods, levers, max_drawdown)
    res["regularite"] = regularity(periods)
    res["refus_ordre_trop_petit"] = too_small(res["totaux"]["refus"])
    res["periodes"] = [{"origine": p["origine"], "mode": p["mode"], "initial": p["initial"], "final": p["final_equity"],
                        "arret": p["halted"], "transactions": (p["metrics"] or {}).get("n", 0)} for p in periods]
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description="Le bot fictif avec 30, 50 ou 70 € de départ, gains réinvestis (descriptif ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h")
    ap.add_argument("--out", default="research/scalp-v1/ia-capital-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        series = {s: after_redenomination(load_series(s, first, LAST_MONTH, args.cache, client)[0]) for s, first in SYMBOLS.items()}
    settings = B.bot_settings()
    paper = DEFAULT_SETTINGS["paper"]
    cand, _ = build_dataset(series, B.TIMEFRAME, B.enabled(settings), paper["fee_rate"], paper["slippage_bps"] / 10_000)
    models = []
    for day in ORIGINS:
        end = _ms(day)
        model, start, verdict = B.origin_model(cand, end, settings)
        models.append({"origine": day, "model": model, "start": start, "end": end, "verdict": verdict})
    max_dd = DEFAULT_SETTINGS["risk"]["max_drawdown"]
    results = {}
    for c in CAPITALS:
        res = measure(series, models, c, max_dd)
        results[f"{c:g}"] = res
        r, g = res["chemins"]["reprise_semestrielle"], res["regularite"]
        print(f"{c:g} €", round(r["capital_final"], 2), f"{r['rendement_annuel']*100:+.2f} %/an", f"perte max {g['perte_max_pct']*100:.1f} %",
              f"52 sem. en perte {g['fenetres_52_semaines']['part_en_perte']*100:.0f} %", flush=True)
    out = {"schema": "ia-capital-v1", "status": "mesure descriptive préenregistrée ; simulation exclusive ; défauts inchangés ; aucune décision d'argent réel",
           "capitaux": results, "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {c: {"chemins": v["chemins"], "regularite": v["regularite"], "refus_ordre_trop_petit": v["refus_ordre_trop_petit"],
                   "entrees": v["totaux"]["entrees"], "frais": v["totaux"]["frais"]} for c, v in results.items()}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-capital-v1", "kind": "result",
                                 "capitaux": summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
