"""Facteurs de performance de la V5 (#132), la position de fond « double élan » retenue comme référence par le
propriétaire le 29 novembre 2026. Étude descriptive préenregistrée (research/scalp-v1/trials.jsonl) : la V5 n'est pas
modifiée. Elle est rejouée telle quelle (core.CoreRules() par défaut) avec core.run, et l'on mesure ce qui explique ses
résultats.

Fenêtres :
- B (1er janvier 2018 → 31 août 2024) : jamais utilisée pour concevoir ni juger la V5 ;
- A (1er septembre 2024 → 31 août 2026) : fenêtre déjà publiée (two-years-2024-09-2026-08.json), rejouée ici sur les
  paires USDT, car les paires USDC du résultat publié ne remontent pas avant 2024 ;
- C (1er septembre → 22 novembre 2026) : postérieure à la conception de la V5 (août 2026) ; période réservée déjà
  consommée par l'évaluation unique (#140).

Univers : les 8 cryptos de la V5 (BTC, ETH, SOL, BNB, XRP, DOGE, ADA, LINK), chacune à partir de sa cotation au comptant
sur Binance. L'univers a été choisi en 2026 : biais du survivant déclaré. Données : archives journalières vérifiées
(moteur.daily_bars), lues dans le cache ; aucun téléchargement si le cache est complet.

Mesures :
- rendement, drawdown, mois positifs et mois battant le marché, contre un marché équipondéré (les cryptos cotées au
  début de chaque mois, rééquilibrées chaque mois) ;
- concentration : part du gain logarithmique portée par le meilleur mois et par les 3 meilleurs, rendement sans eux ;
- contribution de chaque crypto au gain en euros ;
- régime causal : BTC au-dessus ou au-dessous de sa moyenne de 200 jours, connu au jour d par les clôtures jusqu'à
  d − 1 (le même décalage que la décision de la V5) ; rendement de la V5 et du marché dans chaque régime ;
- exposition : part des jours investis, et part investie dans chaque régime.

Lancement : python -m sentinelle.scalp.facteurs_v5 --cache data/scalp-cache
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import core, moteur

SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT")
LISTED = {"BTCUSDT": "2017-08", "ETHUSDT": "2017-08", "SOLUSDT": "2020-08", "BNBUSDT": "2017-11", "XRPUSDT": "2018-05",
          "DOGEUSDT": "2019-07", "ADAUSDT": "2018-04", "LINKUSDT": "2019-01"}
WINDOWS = {"B_hors_conception": ("2018-01-01", "2024-08-31"), "A_publiee": ("2024-09-01", "2026-08-31"),
           "C_apres_conception": ("2026-09-01", "2026-11-22")}
LAST_DAY = "2026-11-22"
CAPITAL = 30.0
REGIME_DAYS = 200
DAY_MS = core.DAY_MS
# Témoin de marché : la 1.0 choisissait les constituants du mois avec toutes les clôtures du mois (lecture ex post,
# réserve de GPT Work sur 56f116e) ; la 1.1 les fixe avec la seule clôture de la veille du mois et reporte une marque
# manquante à la dernière clôture connue. La 1.0 reste rejouable (--market-version 1.0) et ses résultats sont archivés.
MARKET_VERSIONS = {"1.0": "constituants_sur_le_mois_entier", "1.1": "constituants_fixes_au_debut_du_mois"}
MARKET_VERSION = "1.1"


def day_number(text: str) -> int:
    return int(datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000) // DAY_MS


def day_label(day: int) -> str:
    return datetime.fromtimestamp(int(day) * DAY_MS / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


# -- données -----------------------------------------------------------------------------------------------------------
def load_tables(cache, client=None):
    """Ouvertures, clôtures et plus bas journaliers des 8 cryptos (index : numéro du jour), et leur empreinte."""
    bars, prints = {}, {}
    for s in SYMBOLS:
        b, _ = moteur.daily_bars(s, LAST_DAY, cache, client, first=LISTED[s])
        bars[s] = b
        prints[s] = {"premier_jour": day_label(b.index[0]), "dernier_jour": day_label(b.index[-1]), "jours": int(b["c"].notna().sum()),
                     "sha256": hashlib.sha256(b.to_csv(float_format="%.17g", lineterminator="\n").encode()).hexdigest()}
    tables = tuple(pd.DataFrame({s: bars[s][k] for s in SYMBOLS}).sort_index() for k in ("o", "c", "l"))
    return tables, prints


# -- V5 et marché ------------------------------------------------------------------------------------------------------
def run_v5(opens, closes, start: str, end: str, capital: float = CAPITAL) -> dict:
    """La V5 telle que publiée : règles par défaut de core.CoreRules, sans filtre ni stop."""
    return core.run(opens, closes, day_number(start) * DAY_MS, (day_number(end) + 1) * DAY_MS, capital, core.CoreRules())


def equity_series(res: dict) -> pd.Series:
    """Équité à la clôture de chaque jour, indexée par le numéro du jour."""
    return pd.Series({t // DAY_MS - 1: v for t, v in res["curve"]}, dtype=float).sort_index()


def holdings_series(res: dict) -> pd.Series:
    return pd.Series({t // DAY_MS - 1: len(h) > 0 for t, h in res["holdings"]}).sort_index()


def market_equal_weight(closes: pd.DataFrame, start: str, end: str, capital: float = CAPITAL,
                        version: str = MARKET_VERSION, stats: dict | None = None) -> pd.Series:
    """Marché équipondéré, clôture à clôture, sans frais (référence descriptive, comme l'achat-conservation publié).
    Version 1.1 : au début de chaque mois, parts égales des cryptos qui ont une clôture la veille, et seulement elles ;
    une clôture manquante pendant le mois est reportée à la dernière clôture connue (comptée dans « stats »). Sans
    aucune ligne la veille du premier jour (début des données), la décision attend la première clôture observable : les
    constituants sont ceux qui ont une clôture ce jour-là, le premier jour reste plat ; ces débuts sont comptés
    (« debuts_sans_veille », réserve de GPT Work sur df6e286).
    Version 1.0 : il fallait en plus une clôture chaque jour du mois, ce qui lisait l'avenir du mois."""
    if version not in MARKET_VERSIONS:
        raise ValueError(f"version du témoin inconnue : {version}")
    days = closes.loc[day_number(start):day_number(end)]
    months = pd.Series([day_label(d)[:7] for d in days.index], index=days.index)
    value, out = capital, {}
    for _, idx in sorted(days.groupby(months).groups.items()):
        idx = sorted(idx)
        has_eve = idx[0] - 1 in closes.index
        base = closes.loc[idx[0] - 1] if has_eve else closes.loc[idx[0]]
        if not has_eve and stats is not None:
            stats["debuts_sans_veille"] = stats.get("debuts_sans_veille", 0) + 1
        block = closes.loc[idx]
        if version == "1.0":
            live = [s for s in closes.columns if np.isfinite(base[s]) and block[s].notna().all()]
        else:
            live = [s for s in closes.columns if np.isfinite(base[s])]
        if not live:
            for d in idx:
                out[d] = value
            continue
        marks = block[live]
        if version != "1.0":
            if stats is not None:
                stats["marques_reportees"] = stats.get("marques_reportees", 0) + int(marks.isna().sum().sum())
            marks = pd.concat([base[live].to_frame().T, marks]).ffill().iloc[1:]
        rel = marks.div(base[live]).mean(axis=1)
        for d in idx:
            out[d] = value * rel[d]
        value = out[idx[-1]]
    return pd.Series(out, dtype=float).sort_index()


def monthly_returns(equity: pd.Series, capital: float = CAPITAL) -> pd.Series:
    months = pd.Series([day_label(d)[:7] for d in equity.index], index=equity.index)
    last = equity.groupby(months).last()
    return last / last.shift(1).fillna(capital) - 1


def max_drawdown(equity: pd.Series, capital: float = CAPITAL) -> float:
    eq = np.r_[capital, equity.to_numpy()]
    return float(np.max(1 - eq / np.maximum.accumulate(eq)))


# -- facteurs ----------------------------------------------------------------------------------------------------------
def concentration(monthly: pd.Series) -> dict:
    """Part du gain logarithmique total portée par le meilleur mois et par les 3 meilleurs ; rendement sans eux."""
    logs = np.log1p(monthly.to_numpy())
    total = float(logs.sum())
    order = np.argsort(logs)[::-1]
    best1, best3 = float(logs[order[:1]].sum()), float(logs[order[:3]].sum())
    return {"meilleur_mois": monthly.index[order[0]], "rendement_meilleur_mois": float(monthly.iloc[order[0]]),
            "rendement_total": float(math.expm1(total)), "rendement_sans_le_meilleur_mois": float(math.expm1(total - best1)),
            "rendement_sans_les_3_meilleurs_mois": float(math.expm1(total - best3)),
            "part_du_gain_log_meilleur_mois": best1 / total if total > 0 else None,
            "part_du_gain_log_3_meilleurs_mois": best3 / total if total > 0 else None,
            "mois_geometrique_moyen": float(math.expm1(total / len(logs))) if len(logs) else None}


def attribution(res: dict, opens: pd.DataFrame, closes: pd.DataFrame) -> dict:
    """Gain en euros par crypto : produits des ventes − montants engagés + valeur des lots encore ouverts à la fin."""
    side = res["rules"]["fee_per_side"] + res["rules"]["slippage_per_side"]
    pnl, units = {s: 0.0 for s in opens.columns}, {}
    for t in res["trades"]:
        s, d = t["symbol"], t["day"]
        if t["side"] == "achat":
            pnl[s] -= t["value"]
            units[s] = t["value"] * (1 - side) / opens.at[d, s]
        else:
            pnl[s] += t["value"]
            units.pop(s, None)
    last = equity_series(res).index[-1]
    for s, u in units.items():
        pnl[s] += u * closes.at[last, s]
    return {s: float(v) for s, v in pnl.items()}


def regime(closes: pd.DataFrame, days: int = REGIME_DAYS) -> pd.Series:
    """Régime connu au jour d (clôtures jusqu'à d − 1) : « haussier » si le BTC clôture au-dessus de sa moyenne de
    200 jours, « baissier » sinon, « indéterminé » tant que la moyenne n'existe pas."""
    btc = closes["BTCUSDT"]
    sma = btc.rolling(days, min_periods=days).mean()
    label = pd.Series(np.where(sma.isna(), "indéterminé", np.where(btc > sma, "haussier", "baissier")), index=closes.index)
    return label.shift(1).fillna("indéterminé")


def by_regime(equity: pd.Series, market: pd.Series, invested: pd.Series, labels: pd.Series, capital: float = CAPITAL) -> dict:
    """Rendement composé de la V5 et du marché sur les jours de chaque régime (jour d : de la clôture d − 1 à d)."""
    v = pd.Series(np.r_[capital, equity.to_numpy()]).pct_change().iloc[1:].to_numpy()
    m = pd.Series(np.r_[capital, market.reindex(equity.index).ffill().to_numpy()]).pct_change().iloc[1:].to_numpy()
    lab = labels.reindex(equity.index).fillna("indéterminé").to_numpy()
    inv = invested.reindex(equity.index).fillna(False).to_numpy()
    out = {}
    for name in ("haussier", "baissier", "indéterminé"):
        mask = lab == name
        if not mask.any():
            continue
        out[name] = {"jours": int(mask.sum()), "rendement_v5": float(np.prod(1 + v[mask]) - 1), "rendement_marche": float(np.prod(1 + m[mask]) - 1),
                     "part_des_jours_investis": float(inv[mask].mean())}
    return out


def window_report(opens, closes, start: str, end: str, labels: pd.Series, market_version: str = MARKET_VERSION) -> dict:
    res = run_v5(opens, closes, start, end)
    eq = equity_series(res)
    mstats = {"marques_reportees": 0, "debuts_sans_veille": 0}
    mkt = market_equal_weight(closes, start, end, version=market_version, stats=mstats)
    mv, mm = monthly_returns(eq), monthly_returns(mkt)
    inv = holdings_series(res)
    pnl = attribution(res, opens, closes)
    total_gain = res["final_equity"] - CAPITAL
    return {"debut": start, "fin": end, "capital_final_eur": res["final_equity"], "rendement": res["final_equity"] / CAPITAL - 1,
            "drawdown_max": max_drawdown(eq), "ordres": len(res["trades"]), "part_des_jours_investis": float(inv.mean()),
            "marche_equipondere": {"rendement": float(mkt.iloc[-1] / CAPITAL - 1), "drawdown_max": max_drawdown(mkt),
                                   "version": market_version, **({} if market_version == "1.0" else mstats)},
            "mois": int(len(mv)), "mois_positifs": int((mv > 0).sum()), "mois_battant_le_marche": int((mv > mm.reindex(mv.index)).sum()),
            "concentration": concentration(mv), "contribution_par_crypto_eur": pnl,
            "controle_contribution": {"somme_eur": float(sum(pnl.values())), "gain_eur": float(total_gain)},
            "par_regime": by_regime(eq, mkt, inv, labels),
            "mensuel": {k: {"v5": float(mv[k]), "marche": float(mm.get(k, float("nan")))} for k in mv.index}}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Facteurs de performance de la V5 (#132), étude descriptive préenregistrée")
    ap.add_argument("--cache", default="data/scalp-cache")
    ap.add_argument("--out", default="research/scalp-v1/facteurs-v5.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    ap.add_argument("--market-version", choices=sorted(MARKET_VERSIONS), default=MARKET_VERSION)
    args = ap.parse_args(argv)
    t0 = time.time()
    (opens, closes, _lows), prints = load_tables(args.cache)
    labels = regime(closes)
    windows = {name: window_report(opens, closes, a, b, labels, args.market_version) for name, (a, b) in WINDOWS.items()}
    out = {"schema": "scalp-facteurs-v5-v1", "version_marche": args.market_version, "status": "étude descriptive préenregistrée ; V5 inchangée (core.CoreRules) ; simulation exclusive ; aucune règle modifiée",
           "regles_v5": core.CoreRules().__dict__, "capital_eur": CAPITAL, "regime": f"BTC au-dessus de sa moyenne de {REGIME_DAYS} jours, connu la veille",
           "series": prints, "fenetres": windows, "seconds": round(time.time() - t0)}
    previous = json.loads(Path(args.out).read_text(encoding="utf-8")) if Path(args.out).exists() else None
    archives = dict(previous.get("archives", {})) if previous else {}
    if previous and previous.get("version_marche", "1.0") != args.market_version:  # l'autre version, conservée en entier
        archives[previous.get("version_marche", "1.0")] = {k: v for k, v in previous.items() if k != "archives"}
    if archives:
        out["archives"] = archives
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {n: {k: w[k] for k in ("rendement", "drawdown_max", "mois", "mois_positifs", "mois_battant_le_marche")}
               | {"marche": w["marche_equipondere"]["rendement"], "sans_meilleur_mois": w["concentration"]["rendement_sans_le_meilleur_mois"]}
               for n, w in windows.items()}
    print(json.dumps(summary, ensure_ascii=False))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            engine = "facteurs-v5-v1" if args.market_version == "1.0" else f"facteurs-v5-v{args.market_version}"
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": engine, "kind": "result",
                                 "fenetres": summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
