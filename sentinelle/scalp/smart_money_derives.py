"""H1 — Smart Money des dérivés : les meilleurs traders contre la foule (perpétuels BTCUSDT de Binance), préenregistrée.

Ordre de reprise du propriétaire du 29 novembre 2026 : premier palier de +1,50 % géométrique net par semaine sur 30 €
fictifs, capital total, réserve comprise, drawdown visé de 10 %, tous coûts inclus ; deux hypothèses nouvelles au plus,
une spécification chacune, préenregistrées ; témoins R2 rapide (#137, principal), R2 annuel (#145, secondaire) et CASH.
Simulation exclusive : positions longues au comptant ou liquidités, aucun levier, aucun short, aucune promotion.

Information nouvelle. Les archives publiques « metrics » des perpétuels (data.binance.vision), déjà lues par C028 pour
le seul open interest, publient aussi toutes les 5 minutes :
- sum_toptrader_long_short_ratio : rapport long/short des POSITIONS des meilleurs traders (les 20 % de comptes à la
  plus forte marge, définition de Binance) ;
- count_long_short_ratio : rapport long/short des COMPTES de tous les traders (la foule).
Aucun essai du registre n'a utilisé ces deux colonnes.

Mécanisme. Les gros comptes sont en moyenne mieux informés ou mieux capitalisés que la foule (Kyle, 1985) ; quand ils
sont nettement plus acheteurs qu'elle, la demande informée l'emporte et le prix tend à monter ; la foule, souvent du
mauvais côté, sert de contrepartie. Signal du jour d : S_d = ln(ratio des meilleurs traders) − ln(ratio de la foule),
au dernier relevé valide du jour (23 h 55 UTC en général), donc connu avant l'ouverture du jour d + 1.

Spécification unique, fixée avant tout calcul :
- position au comptant BTCUSDT pour le jour h (de l'ouverture de h à l'ouverture de h + 1) : tout le capital si
  S_{h−1} ≥ quantile 2/3 des S antérieurs (fenêtre croissante, au moins 365 jours), liquidités sinon ; relevé
  manquant : liquidités (314 jours en 2022, trous de 25 à 101 jours dans les archives) ; T1 ne compare que les jours où
  le signal est défini ;
- décisions du 1er septembre 2021 au 29 août 2026 ; dernière sortie à l'ouverture du 31 août 2026 ; la période réservée
  (1er septembre → 22 novembre 2026) n'est pas lue ;
- coûts : 0,125 % par côté à chaque changement de position (convention du dépôt), stress à 0,25 % ;
- portefeuille de 30 € marqué à chaque ouverture et à chaque clôture.

Jugement : décalages circulaires du signal par rapport aux rendements (de 30 jours à n − 30 jours, structure temporelle
des deux séries conservée), unilatéral, p = (1 + k) / (1 + K), Holm sur deux tests :
- T1 (causalité) : rendement moyen du BTC les jours signalés moins les autres jours > 0 ;
- T2 (stratégie) : rendement net quotidien moyen > celui des signaux décalés (même profil d'exposition).
Intervalle à 95 % de T1 par blocs mobiles de 20 jours (B = 5000, graine 20261129).
- Avantage établi : p de Holm de T1 < 5 % ET rendement géométrique net > 0 à coûts doublés.
- Apport marginal favorable : deux poches de 15 € sans rééquilibrage (H1 et R2 rapide, 2 septembre 2024 → 31 août
  2026), rendement géométrique combiné ≥ R2 rapide seul ET drawdown combiné ≤ R2 rapide seul.
- Candidate à une observation prospective fictive : les deux. Une candidate n'est pas une promotion.

Lancement : python -m sentinelle.scalp.smart_money_derives --metrics-cache data/scalp-cache --cache data/scalp-cache
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from . import essais, levier, moteur

DAY_MS = 86_400_000
FIRST_DAY, DECISION_FROM, DECISION_TO, EXIT_DAY = "2020-09-01", "2021-09-01", "2026-08-29", "2026-08-31"
MIN_HISTORY, QUANTILE = 365, 2 / 3
SIDE, STRESS = 0.00125, 0.0025
CAPITAL, SLEEVE = 30.0, 15.0
TARGET_WEEK, TARGET_DD, ALPHA, BOOT, SEED, BLOCK, MIN_SHIFT = 0.015, 0.10, 0.05, 5000, 20261129, 20, 30
RAPIDE_WINDOW = ("2024-09-02", "2026-08-31")  # semaines du lundi, communes à R2 rapide (#137)
# Version 1.1 (même défaut que celui relevé par GPT Work sur #218, préenregistrée) : les deux poches sont comparées sur la
# grille commune la plus fine, bornes comprises (union des instants observés), et non plus aux seuls lundis ou jours ;
# toute valeur non finie rend la comparaison indéterminée. Le marquage au pas de la 1.0 reste publié. Signal inchangé.
VERSIONS, VERSION = ("1.0", "1.1"), "1.1"
# Résultats publiés des témoins, contrôlés à chaque lancement.
R2_RAPIDE_PUBLISHED = {"return_pct": 14.44206103382999, "max_drawdown_pct": 8.93675667063989, "trades": 437}
R2_ANNUEL_PUBLISHED = {"return_pct": 358.5298576055033, "max_drawdown_pct": 21.27342537754584, "mean_week_pct": 0.481596124634228}


def day_number(text: str) -> int:
    return int(datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000) // DAY_MS


def day_label(day: int) -> str:
    return datetime.fromtimestamp(int(day) * DAY_MS / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


# -- données -----------------------------------------------------------------------------------------------------------
def reading(path: Path, day: str) -> tuple[float, float] | None:
    """Dernier relevé du jour où les deux rapports sont valides (finis et > 0) : (meilleurs traders, foule)."""
    with zipfile.ZipFile(path) as z:
        d = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])))
    if d.empty:
        return None
    t = pd.to_datetime(d["create_time"], utc=True)
    start = pd.Timestamp(day, tz="UTC")
    top = pd.to_numeric(d["sum_toptrader_long_short_ratio"], errors="coerce")
    crowd = pd.to_numeric(d["count_long_short_ratio"], errors="coerce")
    ok = (t >= start) & (t < start + pd.Timedelta(days=1)) & (top > 0) & (crowd > 0) & np.isfinite(top) & np.isfinite(crowd)
    if not ok.any():
        return None
    i = t[ok].idxmax()
    return float(top[i]), float(crowd[i])


def load_metrics(cache, client, first: str = FIRST_DAY, last: str = DECISION_TO) -> tuple[pd.DataFrame, str]:
    """Rapports quotidiens (index : numéro du jour) et empreinte des relevés retenus."""
    days = [(datetime.strptime(first, "%Y-%m-%d") + timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range((datetime.strptime(last, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days + 1)]

    def one(day):
        try:
            return reading(levier.archive(day, cache, client), day)
        except Exception:  # archive absente ou illisible : jour sans relevé, jamais reconstitué
            return None

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(one, days))
    frame = pd.DataFrame([r if r else (np.nan, np.nan) for r in rows], columns=["top", "crowd"],
                         index=pd.Index([day_number(d) for d in days], name="day"))
    return frame, hashlib.sha256(frame.to_csv(float_format="%.17g", lineterminator="\n").encode()).hexdigest()


# -- signal et stratégie -----------------------------------------------------------------------------------------------
def signal(metrics: pd.DataFrame) -> pd.DataFrame:
    """S_d, seuil (quantile 2/3 des S antérieurs à d, au moins 365 valeurs) et décision du jour d (True : acheter)."""
    s = np.log(metrics["top"]) - np.log(metrics["crowd"])
    threshold = s.shift(1).expanding(min_periods=MIN_HISTORY).quantile(QUANTILE)
    valid = s.notna() & threshold.notna()
    on = (s >= threshold) & valid
    return pd.DataFrame({"s": s, "seuil": threshold, "achat": on, "valide": valid})


def daily_returns(opens: pd.Series, decisions: pd.Series, side: float = SIDE) -> pd.DataFrame:
    """Jour de détention h (ouverture h → ouverture h + 1), position = décision de h − 1. Les frais d'un changement de
    position sont payés à l'ouverture de h ; tout est vendu à l'ouverture qui suit le dernier jour."""
    h = decisions.index + 1
    o = opens.reindex(np.r_[h, h[-1] + 1])
    r = (o.shift(-1) / o - 1).reindex(h)
    p = pd.Series(decisions.to_numpy(dtype=float), index=h)
    turn = p.diff().abs().fillna(p.iloc[0])
    gap = r.isna() & (p > 0)  # cours manquant en position : compté, rendement nul (jamais reconstitué)
    net = p * r.fillna(0.0) - side * turn
    net.iloc[-1] -= side * p.iloc[-1]
    final = pd.Series(0.0, index=h)
    final.iloc[-1] = p.iloc[-1]
    return pd.DataFrame({"r": r, "p": p, "net": net, "turn": turn, "final": final, "trou_en_position": gap})


def equity_curve(frame: pd.DataFrame, opens: pd.Series, closes: pd.Series, capital: float = CAPITAL,
                 side: float = SIDE) -> tuple[pd.Series, float]:
    """Équité marquée à chaque ouverture et, en position, à chaque clôture ; frais payés en euros."""
    marks, value, fees = {}, capital, 0.0
    for h, row in frame.iterrows():
        marks[int(h) * DAY_MS] = value
        fees += value * side * row["turn"]
        o, c = opens.get(h), closes.get(h)
        if row["p"] > 0 and np.isfinite(o) and np.isfinite(c):
            marks[int(h) * DAY_MS + DAY_MS - 1] = value * (1 - side * row["turn"]) * c / o
        if row["final"] > 0:
            fees += value * (1 - side * row["turn"]) * (1 + row["r"]) * side * row["final"]
        value *= 1 + row["net"]
    marks[int(frame.index[-1] + 1) * DAY_MS] = value
    s = pd.Series(marks).sort_index()
    return pd.Series(s.to_numpy(), index=pd.to_datetime(s.index, unit="ms")), float(fees)


def stats(eq: pd.Series, capital: float) -> dict:
    weeks = len(eq.resample("W-SUN").last())
    final = float(eq.iloc[-1])
    geo = float((final / capital) ** (1 / weeks) - 1) if weeks and final > 0 else -1.0
    return {"capital_final_eur": final, "semaines": weeks, "geometrique_hebdomadaire": geo,
            "drawdown_max": float((1 - eq / eq.cummax()).max()), "ecart_au_palier_points": float((geo - TARGET_WEEK) * 100)}


# -- incertitude -----------------------------------------------------------------------------------------------------
def edge(r: np.ndarray, p: np.ndarray) -> float:
    on, off = r[p > 0], r[p == 0]
    return float(on.mean() - off.mean()) if len(on) and len(off) else float("nan")


def shift_test(r: np.ndarray, p: np.ndarray, stat) -> dict:
    """Décalages circulaires de la position par rapport aux rendements ; unilatéral (statistique observée plus grande)."""
    n = len(r)
    observed = stat(r, p)
    null = np.array([stat(r, np.roll(p, k)) for k in range(MIN_SHIFT, n - MIN_SHIFT + 1)])
    k = int((null >= observed - 1e-15).sum())
    return {"methode": "décalages circulaires du signal (30 à n − 30 jours)", "statistique": observed, "decalages": int(len(null)),
            "decalages_au_moins_aussi_extremes": k, "p_unilaterale": (1 + k) / (1 + len(null))}


def block_ci(r: np.ndarray, p: np.ndarray, draws: int = BOOT, seed: int = SEED, block: int = BLOCK) -> list[float]:
    """Intervalle à 95 % de T1 par rééchantillonnage de blocs mobiles de 20 jours (paires rendement, position)."""
    n, rng = len(r), np.random.default_rng(seed)
    starts = rng.integers(0, n - block + 1, size=(draws, n // block + 1))
    idx = (starts[:, :, None] + np.arange(block)).reshape(draws, -1)[:, :n]
    vals = np.array([edge(r[i], p[i]) for i in idx])
    vals = vals[np.isfinite(vals)]
    return [float(np.quantile(vals, 0.025)), float(np.quantile(vals, 0.975))]


# -- témoins -----------------------------------------------------------------------------------------------------------
def r2_rapide(cache) -> tuple[pd.Series, dict]:
    """R2 rapide (#137) rejoué par le code publié (rapide, variante suiveuse, filtre des meneuses), courbe d'équité."""
    from . import desk, rapide

    rules = rapide.SUIVEUSE
    store = Path(cache) / f"rapide-{rules.exit}-2024-01-2026-08.pkl"
    try:  # cache écrit par une autre version de pandas : illisible, les alertes sont reconstruites par le code publié
        cands, _opens, closes = pd.read_pickle(store)
    except Exception:
        cands, _opens, closes = rapide.build(cache, "2024-01", "2026-08", rules=rules)
    start, end = rapide.month_bounds("2024-09")[0], rapide.month_bounds("2026-08")[1] + 1
    result = desk.run(cands, rapide.gate(cands, rapide.open_markets(closes, rules)), start, end)
    m = result["metrics"]
    check = {"publie": R2_RAPIDE_PUBLISHED, "reproduit": {k: float(m[k]) for k in R2_RAPIDE_PUBLISHED}}
    check["identique"] = all(abs(check["reproduit"][k] - v) < 1e-9 for k, v in R2_RAPIDE_PUBLISHED.items())
    curve = sorted(result["curve"])
    eq = pd.Series([v for _, v in curve], index=pd.to_datetime([t for t, _ in curve], unit="ms"))
    return eq[~eq.index.duplicated(keep="last")] / result["capital"], check


def r2_annuel(cache, client) -> tuple[pd.Series, dict]:
    """R2 annuel (#145 : recherche-v1b, univers à la date, fenêtre « toutes ») reproduit par le code publié."""
    from . import recherche as R

    symbols = list(dict.fromkeys(R.UNIVERSES["8 cryptos"] + R.UNIVERSES["BTC + ETH"]))
    tables, _ = moteur.crypto_tables(symbols, R.LAST, cache, client)
    configs, Rm, days, switch, _ = R.build(tables, moteur.etf_prices(cache, R.LAST))
    keep = {}
    res = R.survie(cache, client, configs, Rm, days, switch, keep_series=keep)
    oos = keep["oos"]["R2, fenêtre toutes"]
    s = res["b_univers_a_la_date"]["R2, fenêtre toutes"]
    gaps = {k: float(s[k] - v) for k, v in R2_ANNUEL_PUBLISHED.items()}
    return pd.Series(oos["returns"], index=oos["days"]), {"publie": R2_ANNUEL_PUBLISHED, "ecarts": gaps,
                                                          "concordant_a_0_001_point": all(abs(g) < 1e-3 for g in gaps.values())}


def at(eq: pd.Series, when: pd.Timestamp) -> float:
    """Dernière valeur connue à l'instant « when » (courbe normalisée)."""
    before = eq.loc[:when]
    return float(before.iloc[-1]) if len(before) else float(eq.iloc[0])


def fine_sleeves(h1: pd.Series, witness: pd.Series, start: str, end: str) -> dict:
    """Version 1.1 : les deux poches sur l'union des instants observés de leurs courbes dans [start, fin du jour end],
    bornes comprises, à la dernière valeur connue ; drawdown sur toute la courbe et en fin de semaine (dimanche)."""
    t0, t1 = pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(days=1) - pd.Timedelta(milliseconds=1)
    idx = h1.index.union(witness.index)
    idx = idx[(idx >= t0) & (idx <= t1)].union(pd.DatetimeIndex([t0, t1]))
    asof = lambda c: c[~c.index.duplicated(keep="last")].reindex(c.index.union(idx)).ffill().reindex(idx).fillna(float(c.iloc[0]))  # noqa: E731
    missing = int((~np.isfinite(h1.loc[t0:t1].to_numpy(float))).sum() + (~np.isfinite(witness.loc[t0:t1].to_numpy(float))).sum())
    a, b = asof(h1) / at(h1, t0), asof(witness) / at(witness, t0)
    combo, alone = SLEEVE * a + SLEEVE * b, CAPITAL * b
    week = lambda c: c.resample("W-SUN").last().dropna()  # noqa: E731
    out = {"temoin_seul_30_eur": stats(alone, CAPITAL), "h1_seul_30_eur": stats(CAPITAL * a, CAPITAL), "combine_30_eur": stats(combo, CAPITAL),
           "grille": "union des instants observés des deux courbes, bornes comprises", "points": int(len(idx)),
           "debut": str(idx[0]), "fin": str(idx[-1]), "valeurs_manquantes": missing,
           "drawdown_fin_de_semaine": {"temoin_seul_30_eur": stats(week(alone), CAPITAL)["drawdown_max"],
                                       "combine_30_eur": stats(week(combo), CAPITAL)["drawdown_max"]}}
    out["apport_marginal"] = {
        "geometrique_points": (out["combine_30_eur"]["geometrique_hebdomadaire"] - out["temoin_seul_30_eur"]["geometrique_hebdomadaire"]) * 100,
        "drawdown_points": (out["combine_30_eur"]["drawdown_max"] - out["temoin_seul_30_eur"]["drawdown_max"]) * 100}
    out["comparaison"] = "indéterminée : valeurs manquantes" if missing else "déterminée"
    out["apport_marginal_favorable"] = None if missing else bool(
        out["apport_marginal"]["geometrique_points"] >= 0 and out["apport_marginal"]["drawdown_points"] <= 0)
    return out


def sleeves(h1: pd.Series, witness: pd.Series, start: str, end: str, step: str = "W-MON") -> dict:
    """Deux poches de 15 € sans rééquilibrage, H1 et un témoin (courbes normalisées), marquées à chaque pas. Depuis la 1.1,
    les statistiques principales viennent de la grille fine (``fine_sleeves``) ; le marquage au pas reste publié."""
    if VERSION != "1.0":
        out = fine_sleeves(h1, witness, start, end)
        step_only = _sleeves_at_step(h1, witness, start, end, step)
        out["correlation"], out["pas_de_la_correlation"] = step_only["correlation"], step
        out["marquage_au_pas"] = {k: step_only[k] for k in ("temoin_seul_30_eur", "h1_seul_30_eur", "combine_30_eur", "pas", "points")}
        return out
    return _sleeves_at_step(h1, witness, start, end, step)


def _sleeves_at_step(h1: pd.Series, witness: pd.Series, start: str, end: str, step: str = "W-MON") -> dict:
    """Marquage au pas de la version 1.0 (lundis pour R2 rapide, jours pour R2 annuel)."""
    grid = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq=step)
    a = pd.Series([at(h1, t) for t in grid], index=grid)
    b = pd.Series([at(witness, t) for t in grid], index=grid)
    a, b = a / a.iloc[0], b / b.iloc[0]
    combo = SLEEVE * a + SLEEVE * b
    alone = CAPITAL * b
    ra, rb = a.pct_change().dropna(), b.pct_change().dropna()
    corr = float(ra.corr(rb)) if ra.std() > 0 and rb.std() > 0 else None
    out = {"temoin_seul_30_eur": stats(alone, CAPITAL), "h1_seul_30_eur": stats(CAPITAL * a, CAPITAL),
           "combine_30_eur": stats(combo, CAPITAL), "correlation": corr, "pas": step, "points": int(len(grid))}
    out["apport_marginal"] = {
        "geometrique_points": (out["combine_30_eur"]["geometrique_hebdomadaire"] - out["temoin_seul_30_eur"]["geometrique_hebdomadaire"]) * 100,
        "drawdown_points": (out["combine_30_eur"]["drawdown_max"] - out["temoin_seul_30_eur"]["drawdown_max"]) * 100}
    out["apport_marginal_favorable"] = bool(out["apport_marginal"]["geometrique_points"] >= 0 and out["apport_marginal"]["drawdown_points"] <= 0)
    return out



# -- évaluation ----------------------------------------------------------------------------------------------------------
def evaluate(metrics: pd.DataFrame, opens: pd.Series, closes: pd.Series, rapide_eq: pd.Series | None = None,
             annuel_returns: pd.Series | None = None) -> dict:
    sig = signal(metrics)
    window = slice(day_number(DECISION_FROM), day_number(DECISION_TO))
    decisions, valid = sig["achat"].loc[window], sig["valide"].loc[window]
    base, stress = daily_returns(opens, decisions, SIDE), daily_returns(opens, decisions, STRESS)
    ok = base["r"].notna().to_numpy()
    defined = ok & valid.to_numpy()  # T1 : jours où le signal est défini (un relevé manquant n'est ni « signalé » ni « autre »)
    r, p = base["r"].to_numpy()[ok], base["p"].to_numpy()[ok]
    r1, p1 = base["r"].to_numpy()[defined], base["p"].to_numpy()[defined]
    net_stat = lambda rr, pp: float(np.mean(pp * rr - SIDE * np.abs(np.diff(np.r_[0.0, pp]))))  # noqa: E731
    tests = [{"test": "T1 : rendement du BTC les jours signalés > les autres jours (signal défini)", **shift_test(r1, p1, edge)},
             {"test": "T2 : rendement net quotidien de la stratégie > signaux décalés", **shift_test(r, p, net_stat)}]
    for t, hp in zip(tests, essais.holm([t["p_unilaterale"] for t in tests])):
        t["p_holm"], t["significatif_holm_5pct"] = float(hp), bool(hp < ALPHA)
    (eq, fees), (eq2, fees2) = equity_curve(base, opens, closes, CAPITAL, SIDE), equity_curve(stress, opens, closes, CAPITAL, STRESS)
    hold = pd.Series(True, index=decisions.index)
    bh, _ = equity_curve(daily_returns(opens, hold, SIDE), opens, closes, CAPITAL, SIDE)
    trades = int((base["turn"] > 0).sum() + (base["final"] > 0).sum())
    st, st2 = stats(eq, CAPITAL), stats(eq2, CAPITAL)
    out = {"jours_de_decision": int(len(decisions)), "jours_signales": int(decisions.sum()),
           "releves_manquants": int(metrics["top"].isna().sum()), "jours_sans_cours_en_position": int(base["trou_en_position"].sum()),
           "part_du_temps_investie": float(base["p"].mean()), "ordres": trades,
           "frais_payes_eur": fees, "frais_payes_eur_couts_doubles": fees2,
           "jours_signal_defini": int(defined.sum()),
           "t1_ecart_quotidien": edge(r1, p1), "t1_intervalle_95": block_ci(r1, p1),
           "rendement_moyen_jours_signales": float(r1[p1 > 0].mean()), "rendement_moyen_autres_jours": float(r1[p1 == 0].mean()),
           "tests": tests, "h1_30_eur": st, "h1_30_eur_couts_doubles": st2, "btc_conserve_30_eur": stats(bh, CAPITAL),
           "cash_30_eur": {"capital_final_eur": CAPITAL, "geometrique_hebdomadaire": 0.0, "drawdown_max": 0.0,
                           "ecart_au_palier_points": -TARGET_WEEK * 100}}
    out["avantage_etabli"] = bool(tests[0]["significatif_holm_5pct"] and st2["geometrique_hebdomadaire"] > 0)
    norm = eq / CAPITAL
    if rapide_eq is not None:
        out["avec_r2_rapide"] = sleeves(norm, rapide_eq, *RAPIDE_WINDOW)
    if annuel_returns is not None:
        d0, d1 = int(base.index[0]), int(base.index[-1])
        rr = annuel_returns.loc[d0:d1]
        annual = pd.Series((1 + rr).cumprod().to_numpy(), index=pd.to_datetime((rr.index.to_numpy() + 1) * DAY_MS, unit="ms"))
        out["avec_r2_annuel"] = sleeves(norm, annual, day_label(d0 + 1), day_label(d1), "D")
    favorable = out.get("avec_r2_rapide", {}).get("apport_marginal_favorable", False)
    out["candidate_observation_prospective"] = bool(out["avantage_etabli"] and favorable)
    return out


def main(argv=None):
    global VERSION
    ap = argparse.ArgumentParser(description="H1 : meilleurs traders contre la foule (perpétuels BTCUSDT), simulation")
    ap.add_argument("--metrics-cache", default="data/scalp-cache", help="archives metrics des perpétuels (levier.archive)")
    ap.add_argument("--cache", default="data/scalp-cache", help="archives journalières (BTC au comptant, R2 annuel)")
    ap.add_argument("--rapide-cache", default="data/scalp-cache", help="cache du moteur rapide (R2 rapide)")
    ap.add_argument("--r2-annuel-series", default="", help="série R2 annuel déjà reproduite (.npz : returns, days), facultatif")
    ap.add_argument("--out", default="research/scalp-v1/smart-money-derives-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    ap.add_argument("--version", choices=VERSIONS, default=VERSION)
    args = ap.parse_args(argv)
    VERSION = args.version  # lu par sleeves ; la 1.0 rejoue la publication de babeb18
    t0 = time.time()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        metrics, metrics_sha = load_metrics(args.metrics_cache, client)
        bars, _ = moteur.daily_bars("BTCUSDT", EXIT_DAY, args.cache, client, first="2020-08")
        rapide_eq, rapide_check = r2_rapide(args.rapide_cache)
        if args.r2_annuel_series:
            z = np.load(args.r2_annuel_series)
            annuel, annuel_check = pd.Series(z["returns"], index=z["days"]), {
                "source": args.r2_annuel_series, "sha256": hashlib.sha256(Path(args.r2_annuel_series).read_bytes()).hexdigest()}
        else:
            annuel, annuel_check = r2_annuel(args.cache, client)
    res = evaluate(metrics, bars["o"], bars["c"], rapide_eq, annuel)
    out = {"schema": "scalp-smart-money-derives-v1", "status": "H1 préenregistrée ; spécification unique ; simulation exclusive ; aucune promotion",
           "version": VERSION,
           "donnees": {"metrics_sha256": metrics_sha, "premier_jour": FIRST_DAY, "derniere_decision": DECISION_TO, "sortie": EXIT_DAY,
                       "btc_sha256": hashlib.sha256(bars.loc[:day_number(EXIT_DAY)].to_csv(float_format="%.17g", lineterminator="\n").encode()).hexdigest()},
           "temoins": {"r2_rapide": rapide_check, "r2_annuel": annuel_check}, **res, "seconds": round(time.time() - t0)}
    previous = json.loads(Path(args.out).read_text(encoding="utf-8")) if Path(args.out).exists() else None
    archives = dict(previous.get("archives", {})) if previous else {}
    if previous and previous.get("version", "1.0") != VERSION:  # l'autre version, conservée en entier
        archives[previous.get("version", "1.0")] = {k: v for k, v in previous.items() if k != "archives"}
    if archives:
        out["archives"] = archives
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    keys = ("temoin_seul_30_eur", "combine_30_eur", "correlation", "apport_marginal", "comparaison", "drawdown_fin_de_semaine", "marquage_au_pas")
    summary = {k: res[k] for k in ("jours_signales", "ordres", "t1_ecart_quotidien", "t1_intervalle_95", "avantage_etabli",
                                   "candidate_observation_prospective")}
    summary |= {"h1": {k: res["h1_30_eur"][k] for k in ("geometrique_hebdomadaire", "drawdown_max", "capital_final_eur")},
                "h1_couts_doubles": res["h1_30_eur_couts_doubles"]["geometrique_hebdomadaire"],
                "btc_conserve": res["btc_conserve_30_eur"]["geometrique_hebdomadaire"],
                "tests": {t["test"]: {"k": t["decalages_au_moins_aussi_extremes"], "K": t["decalages"], "p": t["p_unilaterale"], "p_holm": t["p_holm"]} for t in res["tests"]},
                "avec_r2_rapide": {k: res["avec_r2_rapide"][k] for k in keys if k in res["avec_r2_rapide"]},
                "avec_r2_annuel": {k: res["avec_r2_annuel"][k] for k in keys if k in res["avec_r2_annuel"]}}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            engine = "smart-money-derives-v1" if VERSION == "1.0" else f"smart-money-derives-v{VERSION}"
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": engine, "kind": "result",
                                 **summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
