"""Avantage hors échantillon : la sortie X5 de #215, figée, rejouée sur un univers disjoint, et son apport marginal à R2.

Directive du propriétaire du 29 novembre 2026 : atteindre d'abord +1,50 % géométrique net par semaine sur 30 € fictifs,
après tous les coûts, avec un drawdown maximal visé de 10 %. R2 sert de référence. Ne répéter aucune expérience rejetée
sans information nouvelle ; préenregistrer chaque hypothèse. Simulation exclusive : positions longues ou nulles, aucun
levier, aucune promotion.

Information nouvelle. #215 (v1.3) a trouvé une seule sortie significative après Holm sur six memecoins Binance
(2021 → août 2026) : X5, qui vend dès que la demande organique disparaît (+0,92 % net par transaction, p de Holm 0,048),
mais avec un drawdown de 41,6 %. Ces données ont servi à la trouver. Ici, la règle complète est rejouée SANS AUCUN
CHANGEMENT (événement, sortie X5, coûts de 0,125 % par côté, stress à 0,25 %, portefeuille de 30 €, lot ouvert en fin
d'historique selon la convention v1.3) sur des données qu'elle n'a jamais vues : quatorze cryptos non-memecoins,
paires USDC au comptant, du 1er octobre 2023 au 31 août 2026. La période réservée (1er septembre → 22 novembre 2026)
reste protégée par data.guard et n'est pas lue.

Limites déclarées : univers fixé en 2026 pour le moteur unique (biais du survivant), non choisi d'après X5 ; des
promotions sans frais ont pu gonfler les volumes de certaines paires USDC en 2023-2024 (non corrigé).

Apport marginal à R2 : R2 (recherche-v1b, univers à la date, fenêtre « toutes ») est reproduit avec le code publié,
inchangé, et vérifié contre ses statistiques publiées. Deux poches de 15 € sans rééquilibrage : R2 et X5 (une position à
la fois, 80 % engagés, achat refusé sous 10 € : la poche X5 de 15 € n'engage que 12 €). Fenêtre commune : 1er octobre
2023 → 31 août 2026, marquée chaque jour.

Jugement préenregistré : permutation des signes par grappes jeton × semaine ISO, unilatérale, B = 5000, graine
20261129, Holm sur deux tests (rendement net moyen de X5 > 0 ; rendement brut à 24 h des événements > rendement
inconditionnel du jeton).
- Réplication : p de Holm < 5 % pour X5 ET espérance nette > 0 à coûts doublés.
- Apport marginal favorable : sur la fenêtre commune, rendement géométrique combiné ≥ R2 seul ET drawdown combiné ≤ R2
  seul.
- Candidate à une observation prospective fictive : les deux. Une candidate n'est pas une promotion.

Lancement : python -m sentinelle.scalp.avantage_x5 --cache data/scalp-cache --r2-cache data/scalp-cache
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from . import data, essais
from . import flux_memecoins as F

UNIVERSE = {"BTC": ("BTCUSDC", "2023-09"), "ETH": ("ETHUSDC", "2023-09"), "BNB": ("BNBUSDC", "2023-09"),
            "SOL": ("SOLUSDC", "2023-12"), "XRP": ("XRPUSDC", "2023-12"), "ADA": ("ADAUSDC", "2023-12"),
            "AVAX": ("AVAXUSDC", "2024-01"), "DOT": ("DOTUSDC", "2024-01"), "LINK": ("LINKUSDC", "2024-01"),
            "SUI": ("SUIUSDC", "2024-01"), "NEAR": ("NEARUSDC", "2024-03"), "APT": ("APTUSDC", "2024-04"),
            "LTC": ("LTCUSDC", "2024-04"), "TRX": ("TRXUSDC", "2024-09")}
LAST_MONTH = "2026-08"
WINDOW = ("2023-10-01 00:00", "2026-08-31 23:00")
MEMECOIN_WINDOW = ("2021-02-01 00:00", "2026-08-31 23:00")  # descriptif seulement (données de #215)
POLICY, END = "X5_demande_disparue", "conserver_ouvert"
SLEEVE_EUR = 15.0
TARGET_WEEK, TARGET_DD, ALPHA, BOOT, SEED = 0.015, 0.10, 0.05, 5000, 20261129
DAY_MS = 86_400_000
# Statistiques publiées de R2 (research/scalp-v1/recherche-v1.json, controle_biais_de_survie, « R2, fenêtre toutes »).
R2_PUBLISHED = {"return_pct": 358.5298576055033, "max_drawdown_pct": 21.27342537754584, "mean_week_pct": 0.481596124634228}
# Version 1.1 (audit de GPT Work sur d6a7d29, préenregistrée) : le capital initial est le premier sommet du drawdown ; un
# jour sans rendement R2 est compté comme couverture manquante (dates publiées), jamais comme du cash ; R2 rapide (#137),
# témoin principal, est ajouté sur sa fenêtre commune. La 1.0 reste rejouable (--version 1.0).
# Version 1.2 (réexamen de GPT Work sur 075f578, préenregistrée) : une valeur présente mais non finie (NaN) est comptée comme
# une valeur absente, et toute valeur manquante rend la comparaison indéterminée (jamais un apport favorable) ; le risque est
# mesuré sur la grille commune la plus fine, bornes comprises (union des instants observés des deux poches, valeur connue
# à chaque instant), distinct du drawdown hebdomadaire. La 1.1 reste rejouable (--version 1.1).
VERSIONS, VERSION = ("1.0", "1.1", "1.2"), "1.2"
RAPIDE_WINDOW = ("2024-09-02", "2026-08-31")
R2_RAPIDE_PUBLISHED = {"return_pct": 14.44206103382999, "max_drawdown_pct": 8.93675667063989, "trades": 437}


def _ms(text: str) -> int:
    return int(pd.Timestamp(text, tz="UTC").value // 10**6)


# -- données -----------------------------------------------------------------------------------------------------------
def load(cache, client, universe: dict = UNIVERSE) -> dict[str, pd.DataFrame]:
    """Séries horaires (volume et volume acheteur au marché) tirées des archives d'une minute vérifiées ; agrégat en cache."""
    out = {}
    for name, (symbol, first) in universe.items():
        path = Path(cache) / f"{symbol}-1h-flux-{first}-{LAST_MONTH}.npz"
        if path.exists():
            z = np.load(path)
            out[name] = pd.DataFrame({k: z[k] for k in F.FIELDS}, index=pd.Index(z["t"], name="t"))
            continue
        full, _ = data.load_bars(symbol, first, LAST_MONTH, cache, client=client)
        frame = F.hourly_flow(full)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(path, t=frame.index.to_numpy(), **{k: frame[k].to_numpy() for k in F.FIELDS})
        out[name] = frame
    return out


def restrict(feats: dict[str, dict], start_ms: int, end_ms: int) -> dict[str, dict]:
    """Aucun événement hors de la fenêtre (les caractéristiques restent calculées sur tout l'historique antérieur)."""
    out = {}
    for name, f in feats.items():
        t = f["t"]
        out[name] = {**f, "event": f["event"] & (t >= start_ms) & (t <= end_ms)}
    return out


# -- portefeuille avec courbe ------------------------------------------------------------------------------------------
def portfolio_curve(feats: dict[str, dict], capital: float = F.CAPITAL_EUR, policy: str = POLICY, side: float = F.SIDE,
                    start_ms: int | None = None, end_ms: int | None = None, journal: list | None = None) -> tuple[pd.Series, dict]:
    """Même portefeuille que flux_memecoins.portfolio (v1.3 : une position à la fois, 80 % engagés, plancher de 10 €,
    lot ouvert en fin d'historique marqué et jamais encaissé), avec un capital libre et la courbe horaire marquée."""
    events = sorted((int(f["t"][i]), name, int(i)) for name, f in feats.items() for i in np.flatnonzero(f["event"]))
    t0 = start_ms if start_ms is not None else min(int(f["t"][0]) for f in feats.values())
    t1 = end_ms if end_ms is not None else max(int(f["t"][-1]) for f in feats.values())
    hours = np.arange(t0, t1 + F.HOUR_MS, F.HOUR_MS, dtype="int64")
    equity = np.full(len(hours), np.nan)
    wealth, free_from, filled, refused, tail = capital, t0, 0, 0, None
    trades, fees, open_lot = [], 0.0, None
    for t, name, i in events:
        if t < free_from:
            continue
        stake = wealth * F.INVEST_SHARE
        if stake < F.FLOOR_EUR:
            refused += 1
            continue
        f = feats[name]
        r = F.run_exit(f, i + 1, policy, side, stake, end=END)
        if r is None:
            continue
        ha, hb = (int(np.searchsorted(hours, f["t"][j])) for j in (r["entree"], r["sortie"]))
        hb = min(hb, len(hours) - 1)
        equity[filled:ha] = wealth
        marks = wealth - stake + stake * r["marques"][: hb - ha + 1]
        equity[ha:hb + 1] = marks
        fees += stake * (r["frais_achat"] + r["frais_vente"])
        if journal is not None:  # trace réutilisable (#219) : n'influe sur aucun calcul
            journal.append({"jeton": name, "decision_ms": int(f["t"][i]), "entree_ms": int(f["t"][r["entree"]]),
                            "sortie_ms": int(f["t"][r["sortie"]]), "mise_eur": float(stake),
                            "frais_eur": float(stake * (r["frais_achat"] + r["frais_vente"])),
                            "gain_eur": None if r.get("ouvert") else float(stake * r["rendement"]),
                            "statut": "ouvert, marqué" if r.get("ouvert") else "clôturé"})
        if r.get("ouvert"):
            open_lot = {"jeton": name, "liquidites_eur": float(wealth - stake + stake * r["liquidites"]),
                        "valeur_du_lot_eur": float(stake * r["valeur_lot_ouvert"]), "statut": r["statut_fin"]}
            filled, tail = hb + 1, float(marks[-1])
            break
        gain = stake * r["rendement"]
        wealth += gain
        trades.append({"jeton": name, "t": int(f["t"][i]), "gain_eur": float(gain), "mise_eur": float(stake)})
        filled, free_from = hb + 1, int(f["t"][r["sortie"]]) + F.HOUR_MS
    equity[filled:] = wealth if tail is None else tail
    eq = pd.Series(equity, index=pd.to_datetime(hours, unit="ms"))
    return eq, {"capital_initial_eur": capital, "transactions": len(trades), "achats_refuses_sous_10_eur": refused,
                "frais_eur": float(fees), "lot_ouvert_fin_historique": open_lot, **curve_stats(eq, capital)}


def curve_stats(eq: pd.Series, capital: float, version: str | None = None) -> dict:
    """Rendement géométrique hebdomadaire (semaines du dimanche), drawdown sur la courbe marquée, capital final. Depuis
    la 1.1, le capital initial est le premier sommet (une courbe qui commence sous le capital a un drawdown)."""
    weeks = len(eq.resample("W-SUN").last())
    final = float(eq.iloc[-1])
    geo = float((final / capital) ** (1 / weeks) - 1) if weeks and final > 0 else -1.0
    values = eq.to_numpy(float) if (version or VERSION) == "1.0" else np.r_[capital, eq.to_numpy(float)]
    dd = float(np.max(1 - values / np.maximum.accumulate(values)))
    return {"capital_final_eur": final, "semaines": weeks, "geometrique_hebdomadaire": geo,
            "drawdown_max": dd, "ecart_a_l_objectif_points": float((geo - TARGET_WEEK) * 100)}


# -- incertitude ---------------------------------------------------------------------------------------------------------
def cluster_ci(frame: pd.DataFrame, col: str, draws: int = BOOT, seed: int = SEED, level: float = 0.95) -> list[float] | None:
    """Intervalle de confiance de la moyenne par rééchantillonnage des grappes (jeton × semaine ISO), percentiles."""
    if frame.empty:
        return None
    g = frame.groupby("code")[col]
    sums, counts = g.sum().to_numpy(), g.count().to_numpy()
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(sums), size=(draws, len(sums)))
    means = sums[idx].sum(axis=1) / counts[idx].sum(axis=1)
    a = (1 - level) / 2
    return [float(np.quantile(means, a)), float(np.quantile(means, 1 - a))]


# -- R2 ------------------------------------------------------------------------------------------------------------------
def r2_series(cache, client) -> tuple[pd.Series, dict]:
    """R2 reproduit avec le code publié (recherche.build puis recherche.survie), série journalière hors échantillon,
    contrôlée contre les statistiques publiées."""
    from . import moteur, recherche as R

    symbols = list(dict.fromkeys(R.UNIVERSES["8 cryptos"] + R.UNIVERSES["BTC + ETH"]))
    tables, _ = moteur.crypto_tables(symbols, R.LAST, cache, client)
    configs, Rm, days, switch, _ = R.build(tables, moteur.etf_prices(cache, R.LAST))
    keep = {}
    res = R.survie(cache, client, configs, Rm, days, switch, keep_series=keep)
    oos = keep["oos"]["R2, fenêtre toutes"]
    return pd.Series(oos["returns"], index=oos["days"]), r2_check(res["b_univers_a_la_date"]["R2, fenêtre toutes"])


def r2_check(stats: dict) -> dict:
    gaps = {k: float(stats[k] - v) for k, v in R2_PUBLISHED.items()}
    return {"publie": R2_PUBLISHED, "reproduit": {k: float(stats[k]) for k in R2_PUBLISHED}, "ecarts": gaps,
            "identique": all(abs(g) < 1e-9 for g in gaps.values()),
            "concordant_a_0_001_point": all(abs(g) < 1e-3 for g in gaps.values())}


def daily(eq_hourly: pd.Series) -> pd.Series:
    """Valeur à la dernière heure de chaque jour UTC, indexée par numéro de jour."""
    d = eq_hourly.resample("D").last()
    days = (d.index - pd.Timestamp("1970-01-01")) // pd.Timedelta(days=1)  # indépendant de l'unité interne (pandas 2 ou 3)
    return pd.Series(d.to_numpy(), index=np.asarray(days, dtype=int))


def fine_path(a: pd.Series, b: pd.Series, t0: pd.Timestamp, t1: pd.Timestamp, a0: float, b0: float) -> pd.DataFrame:
    """Grille commune la plus fine, bornes comprises : l'union des instants observés de ``a`` et ``b`` dans [t0, t1], plus t0
    et t1 ; à chaque instant, la dernière valeur connue de chaque poche (``a0``, ``b0`` avant sa première observation)."""
    idx = a.index.union(b.index)
    idx = idx[(idx >= t0) & (idx <= t1)].union(pd.DatetimeIndex([t0, t1]))
    asof = lambda s, first: s.reindex(s.index.union(idx)).ffill().reindex(idx).fillna(first)  # noqa: E731
    return pd.DataFrame({"a": asof(a[~a.index.duplicated(keep="last")], a0), "b": asof(b[~b.index.duplicated(keep="last")], b0)})


def risk(combo: pd.Series, alone: pd.Series, capital: float) -> dict:
    """Drawdowns de la combinaison et du témoin seul, sur toute la courbe (grille fine) et aux seules fins de semaine."""
    week = lambda s: s.resample("W-SUN").last().dropna()  # noqa: E731
    dd = lambda s: curve_stats(s, capital)["drawdown_max"]  # noqa: E731
    return {"points": int(len(combo)), "debut": str(combo.index[0]), "fin": str(combo.index[-1]),
            "drawdown_toute_la_courbe": {"combine_30_eur": dd(combo), "temoin_seul_30_eur": dd(alone)},
            "drawdown_hebdomadaire": {"combine_30_eur": dd(week(combo)), "temoin_seul_30_eur": dd(week(alone))}}


def combine(x5_sleeve: pd.Series, r2_returns: pd.Series, start_ms: int, end_ms: int, sleeve: float = SLEEVE_EUR) -> dict:
    """Deux poches sans rééquilibrage : R2 (15 €) et X5 (15 €, plancher de 10 € réel). Mesures sur la fenêtre commune."""
    d0, d1 = start_ms // DAY_MS, end_ms // DAY_MS
    x5 = daily(x5_sleeve).loc[d0:d1]
    missing = x5.index.difference(r2_returns.index)  # jours sans rendement R2 : couverture manquante, jamais du cash
    present = r2_returns.loc[d0:d1].reindex(x5.index)
    nan_present = present.index[present.isna() & present.index.isin(r2_returns.index)]  # présents mais non finis (1.2)
    x5_nan = x5.index[x5.isna()]  # jour sans valeur de la poche X5 (1.2)
    r = present.fillna(0.0)
    r2_eq = sleeve * (1 + r).cumprod()
    total = x5 + r2_eq
    as_time = lambda s: pd.Series(s.to_numpy(), index=pd.to_datetime(s.index.to_numpy() * DAY_MS, unit="ms"))  # noqa: E731
    r2_alone = as_time(2 * r2_eq)
    weekly = lambda s: as_time(s).resample("W-SUN").last().pct_change().dropna()  # noqa: E731
    wx, wr = weekly(x5), weekly(r2_eq)
    corr = float(wx.corr(wr)) if len(wx) > 2 and wx.std() > 0 and wr.std() > 0 else None  # indéfinie si une poche est plate
    out = {"r2_seul_30_eur": curve_stats(r2_alone, 2 * sleeve), "combine_30_eur": curve_stats(as_time(total), 2 * sleeve),
           "correlation_hebdomadaire_x5_r2": corr, "jours": int(len(total)),
           "couverture_r2_manquante": {"jours": int(len(missing)), "dates": [str(pd.Timestamp(int(d) * DAY_MS, unit="ms").date()) for d in missing[:50]]}}
    out["apport_marginal"] = {
        "geometrique_points": float((out["combine_30_eur"]["geometrique_hebdomadaire"] - out["r2_seul_30_eur"]["geometrique_hebdomadaire"]) * 100),
        "drawdown_points": float((out["combine_30_eur"]["drawdown_max"] - out["r2_seul_30_eur"]["drawdown_max"]) * 100)}
    out["apport_marginal_favorable"] = bool(out["apport_marginal"]["geometrique_points"] >= 0 and out["apport_marginal"]["drawdown_points"] <= 0)
    if VERSION not in ("1.0", "1.1"):
        day = lambda d: str(pd.Timestamp(int(d) * DAY_MS, unit="ms").date())  # noqa: E731
        out["couverture_r2_manquante"] |= {"nan_presents": int(len(nan_present)), "dates_nan": [day(d) for d in nan_present[:50]]}
        out["valeurs_x5_manquantes"] = {"jours": int(len(x5_nan)), "dates": [day(d) for d in x5_nan[:50]]}
        # grille fine : chaque heure de la poche X5 ; R2 n'a qu'un rendement par jour, acquis à la dernière heure du jour
        r2_t = pd.Series(r2_eq.to_numpy(), index=pd.to_datetime(r2_eq.index.to_numpy() * DAY_MS + DAY_MS - F.HOUR_MS, unit="ms"))
        t0, t1 = pd.Timestamp(start_ms, unit="ms"), pd.Timestamp(end_ms, unit="ms")
        path = fine_path(x5_sleeve.loc[t0:t1], r2_t, t0, t1, sleeve, sleeve)
        out["risque"] = {"grille": "horaire (poche X5) ; R2 marqué à son dernier rendement journalier connu", **risk(path["a"] + path["b"], 2 * path["b"], 2 * sleeve)}
        out["apport_marginal"]["drawdown_toute_la_courbe_points"] = float(
            (out["risque"]["drawdown_toute_la_courbe"]["combine_30_eur"] - out["risque"]["drawdown_toute_la_courbe"]["temoin_seul_30_eur"]) * 100)
        gaps = len(missing) + len(nan_present) + len(x5_nan)
        out["comparaison"] = "indéterminée : valeurs manquantes" if gaps else "déterminée"
        out["apport_marginal_favorable"] = None if gaps else bool(
            out["apport_marginal"]["geometrique_points"] >= 0 and out["apport_marginal"]["drawdown_points"] <= 0
            and out["apport_marginal"]["drawdown_toute_la_courbe_points"] <= 0)
    return out


def r2_rapide(cache, journal: list | None = None) -> tuple[pd.Series, dict]:
    """R2 rapide (#137) rejoué par le code publié (rapide, variante suiveuse, filtre des meneuses) : courbe normalisée."""
    from . import desk, rapide

    rules = rapide.SUIVEUSE
    try:  # cache du moteur rapide ; illisible (autre version de pandas) : alertes reconstruites par le code publié
        cands, _opens, closes = pd.read_pickle(Path(cache) / f"rapide-{rules.exit}-2024-01-2026-08.pkl")
    except Exception:
        cands, _opens, closes = rapide.build(cache, "2024-01", "2026-08", rules=rules)
    start, end = rapide.month_bounds("2024-09")[0], rapide.month_bounds("2026-08")[1] + 1
    result = desk.run(cands, rapide.gate(cands, rapide.open_markets(closes, rules)), start, end)
    check = {"publie": R2_RAPIDE_PUBLISHED, "reproduit": {k: float(result["metrics"][k]) for k in R2_RAPIDE_PUBLISHED}}
    check["identique"] = all(abs(check["reproduit"][k] - v) < 1e-9 for k, v in R2_RAPIDE_PUBLISHED.items())
    if journal is not None:  # ordres et tailles du témoin (#219), dans l'unité du moteur rapide
        journal.extend({"symbole": p["symbol"], "setup": p["setup"], "decision_ms": int(p["decided_at"]), "sortie_ms": int(p["exit_ms"]),
                        "notionnel": float(p["notional"]), "rendement_net": float(p["net_return"]), "pnl": float(p["pnl"])}
                       for p in result["trades"])
        journal.append({"capital_initial": float(result["capital"])})
    curve = sorted(result["curve"])
    eq = pd.Series([v for _, v in curve], index=pd.to_datetime([t for t, _ in curve], unit="ms"))
    return eq[~eq.index.duplicated(keep="last")] / result["capital"], check


def _at(eq: pd.Series, when) -> float:
    before = eq.loc[:when]
    return float(before.iloc[-1]) if len(before) else float(eq.iloc[0])


def combine_curves(x5_sleeve: pd.Series, witness: pd.Series, start: str, end: str, sleeve: float = SLEEVE_EUR) -> dict:
    """Poche X5 de 15 € (sa courbe) et poche témoin de 15 € (courbe normalisée), sans rééquilibrage, marquées chaque lundi."""
    grid = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="W-MON")
    a = pd.Series([_at(x5_sleeve, t) for t in grid], index=grid) / sleeve
    b = pd.Series([_at(witness, t) for t in grid], index=grid)
    b = b / b.iloc[0]
    combo, alone = sleeve * a + sleeve * b, 2 * sleeve * b
    ra, rb = a.pct_change().dropna(), b.pct_change().dropna()
    corr = float(ra.corr(rb)) if len(ra) > 2 and ra.std() > 0 and rb.std() > 0 else None
    out = {"temoin_seul_30_eur": curve_stats(alone, 2 * sleeve), "combine_30_eur": curve_stats(combo, 2 * sleeve),
           "correlation_hebdomadaire": corr, "semaines_marquees": int(len(grid))}
    if VERSION not in ("1.0", "1.1"):  # grille fine bornes comprises : le chemin, pas seulement les lundis
        t0, t1 = pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(days=1) - pd.Timedelta(milliseconds=1)
        path = fine_path(x5_sleeve, witness, t0, t1, sleeve, float(witness.iloc[0]))
        nan = int(path.isna().to_numpy().sum() + (~np.isfinite(x5_sleeve.loc[t0:t1].to_numpy(float))).sum()
                  + (~np.isfinite(witness.loc[t0:t1].to_numpy(float))).sum())
        fa, fb = path["a"] / sleeve, path["b"] / _at(witness, t0)
        combo_f, alone_f = sleeve * fa + sleeve * fb, 2 * sleeve * fb
        out["marquage_du_lundi"] = {"temoin_seul_30_eur": out.pop("temoin_seul_30_eur"), "combine_30_eur": out.pop("combine_30_eur")}
        out["temoin_seul_30_eur"], out["combine_30_eur"] = curve_stats(alone_f, 2 * sleeve), curve_stats(combo_f, 2 * sleeve)
        out["risque"] = {"grille": "union des instants observés des deux poches (heures de X5, sorties de R2 rapide), bornes comprises",
                         **risk(combo_f, alone_f, 2 * sleeve)}
        out["valeurs_manquantes"] = nan
        out["comparaison"] = "indéterminée : valeurs manquantes" if nan else "déterminée"
    out["apport_marginal"] = {
        "geometrique_points": float((out["combine_30_eur"]["geometrique_hebdomadaire"] - out["temoin_seul_30_eur"]["geometrique_hebdomadaire"]) * 100),
        "drawdown_points": float((out["combine_30_eur"]["drawdown_max"] - out["temoin_seul_30_eur"]["drawdown_max"]) * 100)}
    out["apport_marginal_favorable"] = bool(out["apport_marginal"]["geometrique_points"] >= 0 and out["apport_marginal"]["drawdown_points"] <= 0)
    if out.get("valeurs_manquantes"):
        out["apport_marginal_favorable"] = None
    return out


# -- traces réutilisables pour la comparaison commune de GPT Work (#219) ------------------------------------------------
def _changes(eq: pd.Series) -> list[list]:
    """Courbe sans perte : chaque instant où la valeur change, plus les deux bornes (valeur connue jusqu'au point suivant)."""
    t = np.asarray((eq.index - pd.Timestamp("1970-01-01")) // pd.Timedelta(milliseconds=1), dtype="int64")
    v = eq.to_numpy(float)
    keep = np.r_[True, v[1:] != v[:-1]]
    keep[-1] = True
    return [[int(a), float(b)] for a, b in zip(t[keep], v[keep])]


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def traces(frames: dict[str, pd.DataFrame], r2_returns: pd.Series, rapide_cache: str = "") -> dict:
    """Ordres et tailles, équité horodatée, calendrier et empreintes de X5 et des témoins, rejoués par le code publié."""
    start, end = (_ms(x) for x in WINDOW)
    feats = restrict({n: F.features(fr) for n, fr in frames.items()}, start, end)
    out = {"conventions": {
        "temps": "millisecondes UTC depuis 1970",
        "equite": "[instant, valeur] à chaque changement, bornes comprises ; la valeur vaut jusqu'au point suivant",
        "x5": "heure close ; lot ouvert en fin d'historique marqué, jamais encaissé (v1.3 de #215)",
        "r2_annuel": "rendement du jour d acquis à la dernière heure UTC du jour d ; jour = numéro de jour depuis 1970",
        "r2_rapide": "courbe réalisée aux seules sorties de transactions (desk.run) ; capital et notionnels dans l'unité du moteur",
        "cash": "30 € constants"}}
    for key, capital, (a, b) in (("x5_portefeuille_30_eur", F.CAPITAL_EUR, (start, end)), ("x5_poche_15_eur", SLEEVE_EUR, (start, end)),
                                 ("x5_poche_15_eur_fenetre_r2_rapide", SLEEVE_EUR, (_ms(RAPIDE_WINDOW[0] + " 00:00"), _ms(RAPIDE_WINDOW[1] + " 23:00")))):
        journal = []
        eq, stats = portfolio_curve(restrict(feats, a, b), capital=capital, start_ms=a, end_ms=b, journal=journal)
        out[key] = {"capital_initial_eur": capital, "debut_ms": a, "fin_ms": b, "ordres": journal, "equite": _changes(eq),
                    "statistiques": {k: stats[k] for k in ("capital_final_eur", "geometrique_hebdomadaire", "drawdown_max", "transactions")}}
    d0, d1 = start // DAY_MS, end // DAY_MS
    r = r2_returns.loc[d0:d1]
    out["r2_annuel"] = {"jours": [int(d) for d in r.index], "rendements": [float(x) for x in r.to_numpy(float)],
                        "nan_presents": int(r.isna().sum()), "equite_30_eur": [float(x) for x in 30 * np.cumprod(1 + r.fillna(0).to_numpy(float))]}
    if rapide_cache:
        journal = []
        eq, check = r2_rapide(rapide_cache, journal)
        out["r2_rapide"] = {"fenetre": list(RAPIDE_WINDOW), "controle": check, "capital_initial": journal.pop()["capital_initial"],
                            "ordres": journal, "equite_normalisee": _changes(eq)}
    out["cash"] = {"capital_eur": F.CAPITAL_EUR}
    out["empreintes"] = {k: _sha(v) for k, v in out.items() if k != "conventions"}
    return out


# -- évaluation ----------------------------------------------------------------------------------------------------------
def evaluate(frames: dict[str, pd.DataFrame], r2_returns: pd.Series, memecoin_frames: dict | None = None,
             rapide: pd.Series | None = None) -> dict:
    start, end = (_ms(x) for x in WINDOW)
    feats = restrict({n: F.features(fr) for n, fr in frames.items()}, start, end)
    base, stress = F.study(feats, F.SIDE, END), F.study(feats, F.STRESS, END)
    rows, fwd = pd.DataFrame(base["par_sortie"][POLICY]), pd.DataFrame(base["a_24h"])
    tests = [{"test": "rendement net moyen par transaction > 0 (X5, univers disjoint)", **F.sign_flip_test(rows, "rendement", BOOT, SEED)},
             {"test": "rendement brut à 24 h des événements > rendement inconditionnel à 24 h du jeton", **F.sign_flip_test(fwd, "ecart", BOOT, SEED)}]
    for t, h in zip(tests, essais.holm([t["p_unilaterale"] for t in tests])):
        t["p_holm"], t["significatif_holm_5pct"] = float(h), bool(h < ALPHA)
    m, m2 = F.trade_metrics(base["par_sortie"][POLICY]), F.trade_metrics(stress["par_sortie"][POLICY])
    _, pf30 = portfolio_curve(feats, start_ms=start, end_ms=end)
    _, pf30_2 = portfolio_curve(feats, side=F.STRESS, start_ms=start, end_ms=end)
    sleeve, pf15 = portfolio_curve(feats, capital=SLEEVE_EUR, start_ms=start, end_ms=end)
    combo = combine(sleeve, r2_returns, start, end)
    replicated = bool(tests[0]["significatif_holm_5pct"] and (m2["esperance_nette"] or 0) > 0)
    extra = {}
    if rapide is not None and VERSION != "1.0":  # témoin principal (#137) sur sa fenêtre : poche X5 de 15 € ouverte le 2 septembre 2024
        a, b = _ms(RAPIDE_WINDOW[0] + " 00:00"), _ms(RAPIDE_WINDOW[1] + " 23:00")
        rsleeve, rpf = portfolio_curve(restrict(feats, a, b), capital=SLEEVE_EUR, start_ms=a, end_ms=b)
        extra["avec_r2_rapide"] = {"fenetre": list(RAPIDE_WINDOW), "poche_x5_15_eur": rpf, **combine_curves(rsleeve, rapide, *RAPIDE_WINDOW)}
    if memecoin_frames:  # descriptif, EN ÉCHANTILLON : les données de #215, qui ont servi à trouver X5 ; jamais jugé
        a, b = (_ms(x) for x in MEMECOIN_WINDOW)
        mf = restrict({n: F.features(fr) for n, fr in memecoin_frames.items()}, a, b)
        msleeve, mpf = portfolio_curve(mf, capital=SLEEVE_EUR, start_ms=a, end_ms=b)
        extra["descriptif_en_echantillon_memecoins"] = {"fenetre": list(MEMECOIN_WINDOW), "poche_x5_15_eur": mpf,
                                                        "combinaison_avec_r2": combine(msleeve, r2_returns, a, b),
                                                        "avertissement": "données qui ont servi à trouver X5 : aucune valeur de preuve"}
    return {**extra, "evenements_par_jeton": {n: int(f["event"].sum()) for n, f in sorted(feats.items())},
            "x5": {**m, "esperance_nette_couts_doubles": m2["esperance_nette"],
                   "intervalle_95_esperance_nette": cluster_ci(rows, "rendement"),
                   "lots_ouverts_fin_historique": int(rows["ouvert"].sum()) if len(rows) else 0},
            "a_24h": {"evenements": int(len(fwd)), "brut_moyen": float(fwd["brut"].mean()) if len(fwd) else None,
                      "ecart_moyen": float(fwd["ecart"].mean()) if len(fwd) else None},
            "tests": tests, "portefeuille_x5_30_eur": pf30, "portefeuille_x5_30_eur_couts_doubles": pf30_2,
            "poche_x5_15_eur": pf15, "combinaison_avec_r2": combo, "replication": replicated,
            "candidate_observation_prospective": bool(replicated and combo["apport_marginal_favorable"]
                                                       and extra.get("avec_r2_rapide", {}).get("apport_marginal_favorable", True))}


def main(argv=None):
    global VERSION
    ap = argparse.ArgumentParser(description="X5 hors échantillon (univers disjoint) et apport marginal à R2 (simulation)")
    ap.add_argument("--cache", default="data/scalp-cache", help="archives d'une minute des paires USDC")
    ap.add_argument("--r2-cache", default="data/scalp-cache", help="archives journalières de recherche-v1b")
    ap.add_argument("--r2-series", default="", help="série R2 déjà reproduite (.npz : returns, days), facultatif")
    ap.add_argument("--memecoins-cache", default="", help="cache de #215 : descriptif en échantillon, facultatif")
    ap.add_argument("--rapide-cache", default="", help="cache du moteur rapide (R2 rapide, #137), version 1.1")
    ap.add_argument("--version", choices=VERSIONS, default=VERSION)
    ap.add_argument("--traces", default="", help="écrit les traces réutilisables (#219) dans ce fichier JSON, sans autre calcul")
    ap.add_argument("--out", default="research/scalp-v1/avantage-x5-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    args = ap.parse_args(argv)
    VERSION = args.version  # lu par curve_stats et evaluate ; la 1.0 rejoue la publication de d6a7d29
    t0 = time.time()
    rapide, rapide_check = (r2_rapide(args.rapide_cache) if args.rapide_cache and VERSION != "1.0" else (None, None))
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        frames = {n: fr.loc[: _ms(WINDOW[1])] for n, fr in load(args.cache, client).items()}
        if args.r2_series:
            z = np.load(args.r2_series)
            r2, check = pd.Series(z["returns"], index=z["days"]), {"source": args.r2_series,
                                                                   "sha256": hashlib.sha256(Path(args.r2_series).read_bytes()).hexdigest()}
        else:
            r2, check = r2_series(args.r2_cache, client)
        memes = ({n: fr.loc[: F.last_hour_ms()] for n, fr in F.load(args.memecoins_cache, client).items()}
                 if args.memecoins_cache else None)
    if args.traces:  # export seul : aucun résultat publié n'est recalculé ni modifié
        tr = {"schema": "scalp-avantage-x5-traces-v1", "version": VERSION, "fenetre": list(WINDOW), "r2": check, **traces(frames, r2, args.rapide_cache)}
        Path(args.traces).write_text(json.dumps(tr, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
        print(json.dumps(tr["empreintes"], ensure_ascii=False))
        return tr
    res = evaluate(frames, r2, memes, rapide)
    series = {n: {"symbole": UNIVERSE[n][0], "debut": pd.Timestamp(int(fr.index[0]), unit="ms").strftime("%Y-%m-%d %H:%M"),
                  "fin": pd.Timestamp(int(fr.index[-1]), unit="ms").strftime("%Y-%m-%d %H:%M"), "heures_cotees": int(fr["cote"].sum()),
                  "sha256": F.fingerprint(fr, True)} for n, fr in frames.items()}
    out = {"schema": "scalp-avantage-x5-v1", "status": "préenregistré ; règle X5 de #215 inchangée ; univers disjoint ; simulation exclusive ; aucune promotion",
           "version": VERSION, "fenetre": list(WINDOW), "objectif": {"hebdomadaire": TARGET_WEEK, "drawdown": TARGET_DD}, "r2": check,
           **({"r2_rapide": rapide_check} if rapide_check else {}), "series": series, **res, "seconds": round(time.time() - t0)}
    previous = json.loads(Path(args.out).read_text(encoding="utf-8")) if Path(args.out).exists() else None
    archives = dict(previous.get("archives", {})) if previous else {}
    if previous and previous.get("version", "1.0") != VERSION:  # l'autre version, conservée en entier
        archives[previous.get("version", "1.0")] = {k: v for k, v in previous.items() if k != "archives"}
    if archives:
        out["archives"] = archives
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {"x5": {k: res["x5"][k] for k in ("transactions", "esperance_nette", "esperance_nette_couts_doubles", "intervalle_95_esperance_nette")},
               "tests": {t["test"]: {"k": t["tirages_au_moins_aussi_extremes"], "B": t["tirages"], "p": t["p_unilaterale"], "p_holm": t["p_holm"]} for t in res["tests"]},
               "portefeuille_30_eur": {k: res["portefeuille_x5_30_eur"][k] for k in ("geometrique_hebdomadaire", "drawdown_max", "transactions", "capital_final_eur")},
               "combinaison": {k: res["combinaison_avec_r2"][k] for k in ("r2_seul_30_eur", "combine_30_eur", "correlation_hebdomadaire_x5_r2", "apport_marginal",
                                                                          "risque", "comparaison", "couverture_r2_manquante") if k in res["combinaison_avec_r2"]},
               "replication": res["replication"], "candidate": res["candidate_observation_prospective"]}
    if "avec_r2_rapide" in res:
        summary["avec_r2_rapide"] = {k: res["avec_r2_rapide"][k] for k in ("temoin_seul_30_eur", "combine_30_eur", "correlation_hebdomadaire", "apport_marginal",
                                                                         "risque", "comparaison", "marquage_du_lundi") if k in res["avec_r2_rapide"]}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            engine = "avantage-x5-v1" if VERSION == "1.0" else f"avantage-x5-v{VERSION}"
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": engine, "kind": "result", **summary},
                                ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
