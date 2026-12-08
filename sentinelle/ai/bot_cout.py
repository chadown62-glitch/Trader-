"""Le coût vu par le modèle : cohérence entre l'entraînement et la décision (mesure ia-cout-v1).

Le coût d'un aller-retour exprimé en R (``cost_r``) est une entrée du modèle. Il n'est pas calculé de la même façon
aux deux bouts :

- à l'entraînement (``services/training.py``), avec les seuls frais de la plateforme (0,10 % par ordre) ; les
  résultats appris (R nets) sont eux aussi nets de ces seuls frais ;
- à la décision (``agent.py``, ``cost_rate``), avec les frais **et** le coût de change du portefeuille en euros
  (0,05 % par ordre) : ``cost_r`` y est un tiers plus élevé que tout ce que le modèle a vu pour la même situation.

Un diagnostic en lecture seule (prédictions uniquement, aucun résultat de transaction lu) montre que le modèle ne
retranche pas ce surcoût : son espérance *monte* légèrement quand ``cost_r`` monte (``cost_r`` sert aussi de mesure
inverse de la volatilité). Des situations passent donc le seuil grâce au seul décalage.

Cette mesure **descriptive** rejoue le bot fictif (même moteur, mêmes 12 périodes, 30 et 50 €) avec deux façons de
rendre le coût cohérent, sans rien changer d'autre :

- E0 : le bot par défaut (doit reproduire ia-ecart-v1 E0 et ia-capital-v1 à 50 € à l'identique) ;
- C1 : modèles entraînés au coût complet du compte (frais + change) : entrée et résultats appris cohérents ;
- C2 : modèles inchangés ; à la décision, ``cost_r`` est ramené au coût de l'entraînement et l'espérance est
  diminuée du surcoût de change exprimé en R (correction côté agent, simulée ici sans toucher à l'agent).

La correction est proposée pour sa cohérence, pas pour son résultat : la mesure en documente l'effet. Aucune variante
n'est adoptée ; les défauts ne changent pas ; une correction retenue par le propriétaire serait préenregistrée et
observée en argent fictif avant toute adoption.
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

VARIANTS: dict[str, tuple[str, dict]] = {
    "E0": ("bot par défaut : entraînement aux frais seuls, décision aux frais + change", {}),
    "C1": ("modèles entraînés au coût complet du compte (frais + change)", {"entrainement": "complet"}),
    "C2": ("modèles inchangés, décision ramenée au coût d'entraînement puis change retranché en R", {"decision": "corrigee"}),
}
CAPITALS = (30.0, 50.0)
OUTCOME_COLUMNS = ("outcome", "outcome_r", "exit_ts", "exit_reason", "exit_idx")


def costs(settings: dict) -> tuple[float, float, float]:
    """(frais par ordre, glissement, change par ordre) du portefeuille principal."""
    return (float(settings["paper"]["fee_rate"]), settings["paper"]["slippage_bps"] / 10_000,
            settings["portfolio"]["fx_cost_bps"] / 10_000)


def training_fee(settings: dict, levers: dict) -> float:
    """Frais utilisés pour construire les situations d'apprentissage (``cost_r`` et résultats appris)."""
    fee, _, fx = costs(settings)
    return fee + fx if levers.get("entrainement") == "complet" else fee


def cost_scale(train_fee: float, decision_fee: float, slip: float) -> float:
    """Rapport ``cost_r`` décision / entraînement pour une même situation (même prix, même stop)."""
    return (2 * decision_fee + 2 * slip) / (2 * train_fee + 2 * slip)


class DecisionCorrigee:
    """Le modèle reçoit ``cost_r`` au coût de son entraînement ; l'espérance est diminuée du surcoût exprimé en R.

    Tout le reste (seuil, verdict, version) est celui du modèle enveloppé."""

    def __init__(self, model, train_fee: float, decision_fee: float, slip: float):
        self._model = model
        self._scale = cost_scale(train_fee, decision_fee, slip)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._model, name)

    def predict(self, cand: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        seen = cand.copy()
        seen["cost_r"] = cand["cost_r"] / self._scale
        p, er = self._model.predict(seen)
        return p, np.asarray(er, dtype=float) - (cand["cost_r"].to_numpy(dtype=float) - seen["cost_r"].to_numpy(dtype=float))


def wrap(models: list[dict], settings: dict) -> list[dict]:
    """Variante C2 : chaque modèle enveloppé (l'exploration, sans modèle, est inchangée)."""
    fee, slip, fx = costs(settings)
    return [{**m, "model": None if m["model"] is None else DecisionCorrigee(m["model"], fee, fee + fx, slip)} for m in models]


def skew(model, ctl: pd.DataFrame, scale: float) -> dict:
    """Diagnostic sur les prédictions seules : la même situation vue au coût d'entraînement et au coût de décision."""
    ctl = ctl.drop(columns=[c for c in OUTCOME_COLUMNS if c in ctl.columns]).reset_index(drop=True)
    dec = ctl.copy()
    dec["cost_r"] = ctl["cost_r"] * scale
    _, er_t = model.predict(ctl)
    _, er_d = model.predict(dec)
    er_t, er_d = np.asarray(er_t, dtype=float), np.asarray(er_d, dtype=float)
    delta = dec["cost_r"].to_numpy(dtype=float) - ctl["cost_r"].to_numpy(dtype=float)
    thr = float(model.threshold)
    acc_t, acc_d, acc_full = er_t >= thr, er_d >= thr, (er_t - delta) >= thr
    return {"n": int(len(ctl)), "seuil": thr, "surcout_r": delta, "hausse_esperance": er_d - er_t,
            "acceptes_cout_entrainement": int(acc_t.sum()), "acceptes_decision": int(acc_d.sum()),
            "acceptes_cout_complet": int(acc_full.sum()), "acceptes_grace_au_decalage": int((acc_d & ~acc_full).sum()),
            "refuses_a_cause_du_decalage": int((~acc_d & acc_full).sum())}


def diagnostic(cand: pd.DataFrame, models: list[dict], settings: dict) -> dict:
    """Le décalage sur les situations de chaque période de contrôle (modèles par défaut)."""
    fee, slip, fx = costs(settings)
    scale = cost_scale(fee, fee + fx, slip)
    rows, delta, rise = [], [], []
    for m in models:
        ctl = cand[(cand["decision_ts"] >= m["start"]) & (cand["decision_ts"] < m["end"])]
        if m["model"] is None or len(ctl) == 0:
            rows.append({"origine": m["origine"], "verdict": m["verdict"], "n": int(len(ctl))})
            continue
        s = skew(m["model"], ctl, scale)
        delta.append(s.pop("surcout_r"))
        rise.append(s.pop("hausse_esperance"))
        rows.append({"origine": m["origine"], "verdict": m["verdict"], **s,
                     "surcout_r_median": float(np.median(delta[-1])), "hausse_esperance_moyenne": float(np.mean(rise[-1]))})
    d, r = (np.concatenate(delta), np.concatenate(rise)) if delta else (np.array([]), np.array([]))
    keys = ("acceptes_cout_entrainement", "acceptes_decision", "acceptes_cout_complet", "acceptes_grace_au_decalage",
            "refuses_a_cause_du_decalage")
    return {"facteur_cost_r": scale, "totaux": {k: sum(row.get(k, 0) for row in rows) for k in keys},
            "surcout_r": {"mediane": float(np.median(d)), "p10": float(np.quantile(d, .1)), "p90": float(np.quantile(d, .9))} if len(d) else None,
            "hausse_esperance": {"mediane": float(np.median(r)), "moyenne": float(np.mean(r)),
                                 "part_en_hausse": float(np.mean(r > 0))} if len(r) else None,
            "origines": rows}


def train_models(series: dict, settings: dict, fee: float) -> tuple[pd.DataFrame, list[dict]]:
    slip = settings["paper"]["slippage_bps"] / 10_000
    cand, _ = build_dataset(series, B.TIMEFRAME, B.enabled(settings), fee, slip)
    models = []
    for day in ORIGINS:
        model, start, verdict = B.origin_model(cand, _ms(day), settings)
        models.append({"origine": day, "model": model, "start": start, "end": _ms(day), "verdict": verdict})
    return cand, models


def main(argv=None):
    ap = argparse.ArgumentParser(description="Coût vu par le modèle : entraînement contre décision (descriptif ; simulation)")
    ap.add_argument("--cache", default="data/binance-4h")
    ap.add_argument("--out", default="research/scalp-v1/ia-cout-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    t0 = time.time()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        series = {s: after_redenomination(load_series(s, first, LAST_MONTH, args.cache, client)[0]) for s, first in SYMBOLS.items()}
    settings = B.bot_settings()
    cand, default = train_models(series, settings, training_fee(settings, {}))
    diag = diagnostic(cand, default, settings)
    print("diagnostic", json.dumps(diag["totaux"]), flush=True)
    _, complete = train_models(series, settings, training_fee(settings, VARIANTS["C1"][1]))
    model_sets = {"E0": default, "C1": complete, "C2": wrap(default, settings)}
    verdicts = {code: [m["verdict"] for m in ms] for code, ms in model_sets.items()}
    max_dd = DEFAULT_SETTINGS["risk"]["max_drawdown"]
    results, details = {}, {}
    for capital in CAPITALS:
        key = f"{capital:g}"
        results[key], details[key] = {}, {}
        for code, (label, levers) in VARIANTS.items():
            periods = E.run_variant(series, model_sets[code], {"initial": capital})
            results[key][code] = {"libelle": label, "leviers": levers, **E.summarize(periods, {"initial": capital}, max_dd)}
            details[key][code] = [{k: v for k, v in p.items() if k != "equity"} for p in periods]
            r = results[key][code]["chemins"]["reprise_semestrielle"]
            print(key, code, round(r["capital_final"], 2), f"{r['rendement_annuel']*100:+.2f} %/an",
                  f"DD {r['drawdown_max']*100:.1f} %", results[key][code]["totaux"]["entrees"], "entrées", flush=True)
    ecarts = {key: E.compare(res) for key, res in results.items()}
    out = {"schema": "ia-cout-v1", "status": "mesure descriptive préenregistrée ; simulation exclusive ; défauts inchangés ; aucune variante adoptée",
           "diagnostic": diag, "verdicts": verdicts, "capitaux": results, "ecarts_a_E0": ecarts, "periodes": details,
           "seconds": round(time.time() - t0)}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {"diagnostic": diag["totaux"], "verdicts": verdicts,
               "capitaux": {key: {c: {"chemins": v["chemins"], "totaux": {k: v["totaux"][k] for k in ("entrees", "transactions_closes", "somme_r", "frais")}}
                                  for c, v in res.items()} for key, res in results.items()}, "ecarts_a_E0": ecarts}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "ia-cout-v1", "kind": "result", **summary},
                                ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
