"""Faisabilité du moteur à 30 € : les deux témoins rejoués ordre par ordre avec les contraintes réelles d'exécution.

Ordre du propriétaire du 30 novembre 2026 : « Résoudre la faisabilité du moteur à 30 € avec tous les coûts et
contraintes de lots. » Mesure seulement : aucune règle de stratégie n'est modifiée, aucun paramètre n'est réglé, aucune
hypothèse nouvelle n'est testée.

R2 rapide (#137, témoin principal). Le pupitre publié (desk.run, profil prudent, règles SUIVEUSE et filtre des meneuses)
est rejoué tel quel avec un capital de 30 € convertis en USDC au change daté. Le plancher de 10 unités par ordre et le
plafond de 30 % du capital par position sont ceux du pupitre ; d'autres capitaux sont rejoués à titre descriptif.

R2 annuel (#145, témoin secondaire). Les réglages choisis chaque année par la sélection publiée (recherche.survie, univers
à la date, R2, fenêtre « toutes ») sont rejoués ordre par ordre sur un seul compte de 30 € :
- même logique d'entrée, de sortie et de stop que core.run ; un changement de réglage au 1er janvier vend tout puis
  repart du nouveau réglage ;
- le frein (exposition réduite de moitié) devient des ventes et des rachats de la moitié de chaque position, déclenchés
  par la même règle que la publication (baisse de la courbe sans frein à la clôture de la veille) ;
- la poche de fonds (part 1 − w) est soit fractionnable (optimiste), soit inexécutable et laissée en liquidités ;
- contraintes : montant minimal, pas de quantité et quantité minimale des ordres au marché (règles Binance relevées le
  24 novembre 2026, research/scalp-v1/faisabilite-petit-capital-v1.json, sans nouveau téléchargement), plancher du
  projet de 10 € par achat, frais pris sur l'actif reçu, reliquats invendables comptés à part ;
- change daté : clôture EURUSDT de la veille (archives Binance déjà utilisées par sentinelle/costs/plan.py) ; conversion
  initiale et finale payées.

Limites déclarées : les règles de marché sont celles du relevé (aucun historique public des filtres) ; les paires USDC de
R2 rapide reprennent les règles de la paire USDT de même base ; USDC et USDT sont tenus à parité ; R2 rapide ne marque
ses positions qu'aux sorties. La période réservée (1er septembre → 22 novembre 2026) n'est pas lue.

Lancement : python -m sentinelle.scalp.faisabilite_30 --cache data/scalp-cache --rapide-cache data/scalp-cache
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from . import actifs, core, moteur, recherche, signaux

DAY_MS = core.DAY_MS
CAPITAL_EUR = 30.0
FLOOR_EUR = 10.0  # plancher du projet par achat (#215, portefeuille de 30 €)
FX_FEE = 0.001  # conversion EUR ↔ USDT sur la paire EURUSDT, sans remise BNB
CAPITALS_EUR = (30.0, 50.0, 100.0, 1000.0)  # descriptif : aucun n'est choisi d'après le résultat
RULES_FILE = Path(__file__).resolve().parents[2] / "research" / "scalp-v1" / "faisabilite-petit-capital-v1.json"
TARGET_WEEK, TARGET_DD = 0.015, 0.10
R2_RAPIDE_START, R2_RAPIDE_END = "2024-09-02", "2026-08-31"
# Version 1.1 (défaut déclaré après le calcul v1.0, préenregistrée) : un reliquat invendable est revendu à l'ouverture dès
# qu'il respecte le pas et le minimum de la plateforme, et seuls les reliquats vendables à la clôture comptent dans la
# valeur. En v1.0, un reliquat restait gelé et hors de la valeur jusqu'au rachat du même actif. --version 1.0 la rejoue.
VERSIONS, VERSION = ("1.0", "1.1"), "1.1"
SCENARIOS = {
    "S0 sans contrainte": {"lots": False, "floor": False, "etf": "fractionnable"},
    "S1 règles de la plateforme": {"lots": True, "floor": False, "etf": "fractionnable"},
    "S2 plateforme + plancher de 10 €": {"lots": True, "floor": True, "etf": "fractionnable"},
    "S3 S2 + fonds inexécutables": {"lots": True, "floor": True, "etf": "liquidités"},
}


# -- règles de marché ----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Market:
    step: float = 0.0
    min_qty: float = 0.0
    min_notional: float = 0.0


def load_markets(path: Path = RULES_FILE) -> tuple[dict[str, Market], dict]:
    raw = path.read_bytes()
    pairs = json.loads(raw)["regles"]["paires"]
    out = {s: Market(float(p["market_step"]), float(p["min_qty"]),
                     float(p["min_notional"]) if p.get("min_notional_applies_to_market", True) else 0.0) for s, p in pairs.items()}
    return out, {"fichier": str(path.relative_to(path.parents[2])), "sha256": hashlib.sha256(raw).hexdigest(),
                 "releve_utc": json.loads(raw)["regles"]["releve_utc"], "paires": len(out)}


def floor_to(x: float, step: float) -> float:
    if step <= 0:
        return x
    return math.floor(x / step * (1 + 1e-12)) * step


# -- compte ordre par ordre ----------------------------------------------------------------------------------------------
class Book:
    """Poche crypto d'un compte unique : liquidités, positions en quantités, reliquats invendables. Sans contrainte
    (``lots=False``), les ordres sont ceux de core.run au centime près (test)."""

    def __init__(self, cash: float, markets: dict[str, Market], *, lots: bool, floor=None):
        self.cash, self.markets, self.lots, self.floor = cash, markets, lots, floor
        self.units, self.peak, self.blocked, self.dust = {}, {}, {}, {}
        self.n = {"achats": 0, "ventes": 0, "achats_refuses_minimum_plateforme": 0, "achats_refuses_plancher_projet": 0,
                  "ventes_impossibles_sous_minimum": 0, "achats_regles_inconnues": 0}
        self.fees = 0.0

    def _market(self, s):
        return self.markets.get(s)

    def buy(self, s: str, budget: float, price: float, side_cost: float, day: int) -> bool:
        if budget <= 0 or not np.isfinite(price) or price <= 0:
            return False
        if not self.lots:
            self.units[s] = self.units.get(s, 0.0) + budget * (1 - side_cost) / price
            self.cash -= budget
            self.fees += budget * side_cost
            self.n["achats"] += 1
            return True
        m = self._market(s)
        if m is None:
            self.n["achats_regles_inconnues"] += 1
            return False
        qty = floor_to(budget / price, m.step)
        notional = qty * price
        if notional < m.min_notional or qty < m.min_qty or qty <= 0:
            self.n["achats_refuses_minimum_plateforme"] += 1
            return False
        if self.floor is not None and notional < self.floor(day):
            self.n["achats_refuses_plancher_projet"] += 1
            return False
        self.cash -= notional
        self.fees += notional * side_cost
        self.units[s] = self.units.get(s, 0.0) + qty * (1 - side_cost) + self.dust.pop(s, 0.0)  # le reliquat rejoint le solde
        self.n["achats"] += 1
        return True

    def sell(self, s: str, qty: float, price: float, side_cost: float) -> float:
        """Vend ``qty`` (au plus le solde) ; renvoie le produit. Sous les minimums, rien n'est vendu."""
        held = self.units.get(s, 0.0)
        qty = min(qty, held)
        if qty <= 0 or not np.isfinite(price):
            return 0.0
        if self.lots:
            m = self._market(s) or Market()
            qty = floor_to(qty, m.step)
            if qty * price < m.min_notional or qty < m.min_qty or qty <= 0:
                self.n["ventes_impossibles_sous_minimum"] += 1
                return 0.0
        proceeds = qty * price * (1 - side_cost)
        self.fees += qty * price * side_cost
        self.cash += proceeds
        self.units[s] = held - qty
        self.n["ventes"] += 1
        return proceeds

    def close(self, s: str, price: float, side_cost: float) -> bool:
        """Solde une position ; le reste invendable (sous le pas ou sous le minimum) devient un reliquat."""
        self.sell(s, self.units.get(s, 0.0), price, side_cost)
        left = self.units.pop(s, 0.0)
        self.peak.pop(s, None)
        if left > 1e-15:
            self.dust[s] = self.dust.get(s, 0.0) + left
        return left <= 1e-15

    def value(self, prices) -> float:
        return self.cash + sum(u * prices[s] for s, u in self.units.items() if np.isfinite(prices[s]))

    def dust_value(self, prices) -> float:
        return sum(u * prices[s] for s, u in self.dust.items() if np.isfinite(prices[s]))

    def _sellable(self, s: str, qty: float, price: float) -> float:
        m = self._market(s) or Market()
        q = floor_to(qty, m.step)
        return q if np.isfinite(price) and q > 0 and q * price >= m.min_notional and q >= m.min_qty else 0.0

    def sellable_dust_value(self, prices) -> float:
        """Valeur des reliquats qui respectent le pas et le minimum de la plateforme (version 1.1)."""
        return sum(self._sellable(s, u, prices[s]) * prices[s] for s, u in self.dust.items() if np.isfinite(prices[s]))

    def sell_orphans(self, prices, side_cost: float) -> None:
        """Version 1.1 : un reliquat redevenu vendable est vendu ; ce qui reste sous le pas demeure un reliquat."""
        for s, u in list(self.dust.items()):
            q = self._sellable(s, u, prices[s])
            if q <= 0:
                continue
            self.cash += q * prices[s] * (1 - side_cost)
            self.fees += q * prices[s] * side_cost
            self.n["reliquats_revendus"] = self.n.get("reliquats_revendus", 0) + 1
            left = u - q
            if left > 1e-15:
                self.dust[s] = left
            else:
                del self.dust[s]


def core_day(book: Book, d: int, rules: core.CoreRules, rank, vol, opens, closes, lows) -> None:
    """Une journée de core.run sur le compte (mêmes décisions, mêmes budgets), ordres passés par ``book``."""
    side_cost = rules.fee_per_side + rules.slippage_per_side
    keep_limit = rules.keep_rank or rules.top
    r = rank.loc[d]
    free = {s for s in rank.columns if book.blocked.get(s, -1) < d}
    keep = {s for s in book.units if s in free and r[s] <= keep_limit}
    target = keep | {s for s in free if r[s] <= rules.top}
    for s in [s for s in book.units if s not in keep]:
        if np.isfinite(opens.at[d, s]):
            book.close(s, opens.at[d, s], side_cost)
    new = sorted((s for s in target if s not in book.units and np.isfinite(opens.at[d, s])), key=lambda s: r[s])
    slots = rules.top - len(book.units)
    worth = book.cash + sum(u * opens.at[d, s] for s, u in book.units.items() if np.isfinite(opens.at[d, s]))
    for s in new[:max(0, slots)]:
        budget = book.cash / max(1, slots)
        if rules.vol_target:
            v = vol.at[d, s]
            scale = min(1.0, rules.vol_target / v) if np.isfinite(v) and v > 0 else 0.0
            budget = min(budget, worth / rules.top * scale)
        if budget <= 0:
            continue
        if book.buy(s, budget, opens.at[d, s], side_cost, d):
            slots -= 1
            book.peak[s] = opens.at[d, s]
    if rules.trailing_stop and lows is not None:
        for s in list(book.units):
            stop = (1 - rules.trailing_stop) * book.peak[s]
            if np.isfinite(lows.at[d, s]) and lows.at[d, s] <= stop:
                book.close(s, min(stop, opens.at[d, s]), side_cost)
                book.blocked[s] = d + rules.cooldown_days
    for s in book.units:
        if np.isfinite(closes.at[d, s]):
            book.peak[s] = max(book.peak[s], closes.at[d, s])


# -- statistiques --------------------------------------------------------------------------------------------------------
def curve_stats(eq: pd.Series, capital: float) -> dict:
    """Semaine géométrique (semaines du dimanche) et drawdown sur toutes les marques, capital initial compris."""
    weeks = len(eq.resample("W-SUN").last())
    final = float(eq.iloc[-1])
    geo = float((final / capital) ** (1 / weeks) - 1) if weeks and final > 0 else -1.0
    values = np.r_[capital, eq.to_numpy(float)]
    dd = float(np.max(1 - values / np.maximum.accumulate(values)))
    return {"capital_final_eur": final, "semaines": weeks, "geometrique_hebdomadaire": geo, "drawdown_max": dd,
            "ecart_au_palier_points": float((geo - TARGET_WEEK) * 100), "drawdown_conforme": bool(dd <= TARGET_DD)}


def rate(fx: pd.Series, d: int) -> float:
    """Dernière clôture EURUSDT connue au jour d ; avant la cotation de la paire (janvier 2020), la première clôture
    publiée (écart de quelques jours, déclaré)."""
    known = fx.loc[:d]
    return float(known.iloc[-1]) if len(known) else float(fx.iloc[0])


def to_time(days) -> pd.DatetimeIndex:
    return pd.to_datetime(np.asarray(days, dtype="int64") * DAY_MS + DAY_MS - 1, unit="ms")


# -- R2 annuel ordre par ordre -------------------------------------------------------------------------------------------
@dataclass
class R2Plan:
    """Ce que la sélection publiée a décidé : réglage par année, exposition du frein par jour, poche de fonds."""
    days: np.ndarray            # jours de la fenêtre hors échantillon
    config_by_year: dict        # année -> indice dans configs
    configs: list               # réglages publiés (recherche.survie)
    exposure: dict              # indice de réglage -> pd.Series(jour -> 0,5 ou 1), règle publiée du frein
    rg: pd.Series               # rendement journalier de la poche de fonds (jour -> rendement)


def replay_r2(plan: R2Plan, tables, members, fx: pd.Series, markets, scenario: dict, capital_eur: float = CAPITAL_EUR,
              cost_scale: float = 1.0, in_eur: bool = True) -> dict:
    """Le compte de ``capital_eur`` suit la sélection publiée jour par jour. ``in_eur=False`` neutralise le change (contrôle
    de décomposition) ; ``cost_scale`` multiplie frais et glissement (stress)."""
    opens, closes, lows = tables
    if not in_eur:
        fx = pd.Series(1.0, index=fx.index)
    years = pd.to_datetime(plan.days * DAY_MS, unit="ms").year.to_numpy()
    fx_at = lambda d: rate(fx, d)  # noqa: E731  (clôture du jour d, connue à sa clôture)
    floor = (lambda d: FLOOR_EUR * fx_at(d - 1)) if scenario["floor"] else None
    book = Book(capital_eur * fx_at(plan.days[0] - 1) * (1 - FX_FEE), markets, lots=scenario["lots"], floor=floor)
    etf_cost = actifs.SIDE_COST * cost_scale
    signal_cache, current, exposure_now = {}, None, 1.0
    etf, idle, reserve, sold, etf_sold = 0.0, 0.0, 0.0, {}, 0.0  # fonds, part inexécutable, réserve du frein
    marks, dust_marks = [], []
    events = {"changements_de_reglage": 0, "freins": 0, "fins_de_frein": 0, "reequilibrages_non_faits": 0}
    for i, d in enumerate(plan.days):
        k = plan.config_by_year[int(years[i])]
        cfg = plan.configs[k]
        rules = replace(cfg["rules"], fee_per_side=cfg["rules"].fee_per_side * cost_scale,
                        slippage_per_side=cfg["rules"].slippage_per_side * cost_scale)
        side_cost = rules.fee_per_side + rules.slippage_per_side
        w = cfg["mix"]
        if k not in signal_cache:
            signal_cache[k] = core.signals(closes, cfg["rules"], members)
        rank, vol = signal_cache[k]
        new_year = i > 0 and years[i] != years[i - 1]
        if i == 0 or (new_year and k != current):  # départ, ou changement de réglage : tout est vendu au 1er janvier
            if current is not None:
                for s in list(book.units):
                    book.close(s, opens.at[d, s], side_cost)
                book.blocked = {}
                events["changements_de_reglage"] += 1
            book.cash += reserve + idle + etf * (1 - etf_cost)
            etf, idle, reserve, sold, etf_sold, exposure_now = 0.0, 0.0, 0.0, {}, 0.0, 1.0
            if w < 1.0:
                move = (1 - w) * book.cash
                book.cash -= move
                if scenario["etf"] == "fractionnable":
                    etf = move * (1 - etf_cost)
                else:
                    idle = move  # fonds inexécutables à ce capital : la part reste en liquidités
            current = k
        elif new_year and w < 1.0:
            events["reequilibrages_non_faits"] += 1  # même réglage : la publication rééquilibre les poches (déclaré)
        e = float(plan.exposure[k].get(d, 1.0)) if cfg["brake"] else 1.0
        if e < exposure_now:  # frein : la moitié de chaque position est vendue, la moitié des liquidités mise de côté
            for s in list(book.units):
                before = book.cash
                book.sell(s, book.units[s] / 2, opens.at[d, s], side_cost)
                sold[s] = sold.get(s, 0.0) + (book.cash - before)
            half = (book.cash - sum(sold.values())) / 2
            reserve += sum(sold.values()) + half
            book.cash -= sum(sold.values()) + half
            etf_sold = etf / 2
            etf -= etf_sold
            reserve += etf_sold * (1 - etf_cost)
            events["freins"] += 1
        elif e > exposure_now:  # fin du frein : ce qui a été vendu est racheté, le reste de la réserve revient
            book.cash += reserve
            reserve = 0.0
            for s, amount in sold.items():
                if s in book.units and np.isfinite(opens.at[d, s]):
                    book.buy(s, amount, opens.at[d, s], side_cost, d)
            back = min(book.cash, etf_sold * (1 - etf_cost))
            book.cash -= back
            etf += back * (1 - etf_cost)
            sold, etf_sold = {}, 0.0
            events["fins_de_frein"] += 1
        exposure_now = e
        if VERSION != "1.0" and scenario["lots"]:
            book.sell_orphans(opens.loc[d], side_cost)
        core_day(book, d, rules, rank, vol, opens, closes, lows)
        etf *= 1 + float(plan.rg.get(d, 0.0))
        fx_d = fx_at(d)
        sellable_dust = book.sellable_dust_value(closes.loc[d]) if VERSION != "1.0" and scenario["lots"] else 0.0
        marks.append((book.value(closes.loc[d]) + reserve + idle + etf + sellable_dust) / fx_d)
        dust_marks.append(book.dust_value(closes.loc[d]) / fx_d)
    eq = pd.Series(marks, index=to_time(plan.days))
    eq.iloc[-1] *= 1 - FX_FEE  # retour en euros
    return {"statistiques": curve_stats(eq, capital_eur), "ordres": dict(book.n), "evenements": events,
            "frais_eur": book.fees / fx_at(plan.days[-1]), "reliquats_fin_eur": float(dust_marks[-1]),
            "reliquats_max_eur": float(max(dust_marks)), "curve": eq}


def published_r2(plan: R2Plan, returns: np.ndarray, capital_eur: float = CAPITAL_EUR) -> dict:
    eq = pd.Series(capital_eur * np.cumprod(1 + returns), index=to_time(plan.days))
    return curve_stats(eq, capital_eur)


# -- R2 rapide au pupitre ------------------------------------------------------------------------------------------------
def replay_rapide(cands, take, start_ms: int, end_ms: int, fx: pd.Series, capital_eur: float, profile=None) -> dict:
    from . import desk

    d0 = start_ms // DAY_MS
    capital = capital_eur * rate(fx, d0 - 1) * (1 - FX_FEE)
    res = desk.run(cands, take, start_ms, end_ms, profile or desk.Profile(), capital)
    curve = sorted(res["curve"])
    days = np.array([t // DAY_MS for t, _ in curve])
    eur = [v / rate(fx, dd - 1) for (_, v), dd in zip(curve, days)]  # change de la veille
    idx = pd.to_datetime([t for t, _ in curve], unit="ms")
    eq = pd.Series(eur, index=idx)
    eq = eq[~eq.index.duplicated(keep="last")]
    end_day = end_ms // DAY_MS - 1
    eq.loc[to_time([end_day])[0]] = float(res["final_equity"]) / rate(fx, end_day)  # clôture du dernier jour
    eq = eq.sort_index()
    eq.iloc[-1] *= 1 - FX_FEE
    notionals = [p["notional"] for p in res["trades"]]
    return {"capital_eur": capital_eur, "capital_usdc": capital, "transactions": len(res["trades"]),
            "refus": dict(res["refusals"]), "plafond_par_position_usdc": capital * res["profile"]["max_position"],
            "notionnel_median_usdc": float(np.median(notionals)) if notionals else None,
            "statistiques": curve_stats(eq, capital_eur), "metrics_moteur": res["metrics"]}


# -- préparation -------------------------------------------------------------------------------------------------------
def fx_series(cache, client) -> tuple[pd.Series, dict]:
    bars, report = signaux.load_bars("EURUSDT", cache, client)
    c = bars["c"].astype(float).ffill()
    raw = c.to_csv(float_format="%.17g", lineterminator="\n").encode()
    return c, {"symbole": "EURUSDT", "jours": int(len(c)), "premier_jour": int(c.index[0]), "dernier_jour": int(c.index[-1]),
               "sha256": hashlib.sha256(raw).hexdigest(), "archives": len(report.get("files", []))}


def r2_plan(cache, client) -> tuple[R2Plan, tuple, pd.DataFrame, np.ndarray, dict]:
    """Rejoue la sélection publiée (code inchangé) et reconstitue ses entrées : tables, univers à la date, réglages."""
    symbols = list(dict.fromkeys(recherche.UNIVERSES["8 cryptos"] + recherche.UNIVERSES["BTC + ETH"]))
    tables8, _ = moteur.crypto_tables(symbols, recherche.LAST, cache, client)
    configs8, Rm, days8, switch, _ = recherche.build(tables8, moteur.etf_prices(cache, recherche.LAST))
    keep = {}
    res = recherche.survie(cache, client, configs8, Rm, days8, switch, keep_series=keep)
    oos = keep["oos"]["R2, fenêtre toutes"]
    configs = keep["configs"]
    loaded = {s: recherche.candidate_bars(s, recherche.LAST, cache, client) for s in recherche.CANDIDATES}
    bars = {s: b for s, (b, r) in loaded.items() if r.get("listed") and len(b)}
    tables = tuple(pd.DataFrame({s: b[k] for s, b in bars.items()}).sort_index() for k in ("o", "c", "l"))
    quote = pd.DataFrame({s: b["q"] for s, b in bars.items()}).sort_index()
    members = recherche.point_in_time_members(quote)
    grid = pd.RangeIndex(moteur._day(recherche.WARMUP), moteur._day(recherche.LAST) + 1)
    starts = recherche.year_starts(grid)
    prices = moteur.etf_prices(cache, recherche.LAST)
    rg_full = moteur.actions_pocket(prices, int(grid[0]) - 400, int(grid[-1]))["equity"].reindex(grid).ffill().pct_change().fillna(0.0)
    exposure = {}
    for k in sorted({int(v["index"]) for v in oos["chosen"].values()}):
        cfg = configs[k]
        run = core.run(*tables[:2], int(grid[0]) * DAY_MS, (int(grid[-1]) + 1) * DAY_MS, 1000.0, cfg["rules"], lows=tables[2],
                       members=members)
        eq = pd.Series({t // DAY_MS - 1: v for t, v in run["curve"]}).reindex(grid).ffill().fillna(1000.0)
        rc = eq.pct_change().fillna(0.0).to_numpy()
        side = cfg["mix"] * (moteur.FEE + recherche.PIT_SLIPPAGE) + (1 - cfg["mix"]) * actifs.SIDE_COST
        rm = recherche.mix_returns(rc, rg_full.to_numpy(), cfg["mix"], starts, moteur.FEE + recherche.PIT_SLIPPAGE, actifs.SIDE_COST)
        if cfg["brake"]:
            braked = recherche.brake_returns(rm, cfg["brake"], 0.5 * side)
            keep_days = grid >= moteur._day(recherche.FIRST)
            if not np.allclose(braked[keep_days], keep["P"][k], atol=1e-12, rtol=0):
                raise RuntimeError("le frein reconstitué ne reproduit pas la série publiée")
            dd = 1 - np.cumprod(1 + rm) / np.maximum.accumulate(np.cumprod(1 + rm))
            exposure[k] = pd.Series(np.r_[1.0, np.where(dd[:-1] > cfg["brake"], 0.5, 1.0)], index=grid)
        else:
            exposure[k] = pd.Series(1.0, index=grid)
    plan = R2Plan(days=np.asarray(oos["days"]), config_by_year={int(y): int(v["index"]) for y, v in oos["chosen"].items()},
                  configs=configs, exposure=exposure, rg=rg_full)
    check = {k: float(v) for k, v in res["b_univers_a_la_date"]["R2, fenêtre toutes"].items() if k in ("return_pct", "max_drawdown_pct", "mean_week_pct")}
    return plan, tables, members, np.asarray(oos["returns"]), check


def rapide_inputs(cache):
    from . import rapide

    rules = rapide.SUIVEUSE
    try:  # cache écrit par une autre version de pandas : illisible, alertes reconstruites par le code publié
        cands, _opens, closes = pd.read_pickle(Path(cache) / f"rapide-{rules.exit}-2024-01-2026-08.pkl")
    except Exception:
        cands, _opens, closes = rapide.build(cache, "2024-01", "2026-08", rules=rules)
    start, end = rapide.month_bounds("2024-09")[0], rapide.month_bounds("2026-08")[1] + 1
    return cands, rapide.gate(cands, rapide.open_markets(closes, rules)), start, end


def label(cfg) -> str:
    return recherche.label(cfg["universe"], cfg["rules"], cfg["mix"], cfg["brake"])


def main(argv=None):
    global VERSION
    ap = argparse.ArgumentParser(description="Faisabilité du moteur à 30 € (R2 rapide et R2 annuel, ordre par ordre ; simulation)")
    ap.add_argument("--cache", default="data/scalp-cache", help="archives journalières (R2 annuel, EURUSDT)")
    ap.add_argument("--rapide-cache", default="data/scalp-cache", help="cache du moteur rapide (R2 rapide)")
    ap.add_argument("--out", default="research/scalp-v1/faisabilite-30-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    ap.add_argument("--version", choices=VERSIONS, default=VERSION)
    args = ap.parse_args(argv)
    VERSION = args.version  # lu par replay_r2 ; la 1.0 rejoue le calcul publié
    t0 = time.time()
    markets, rules_src = load_markets()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        fx, fx_src = fx_series(args.cache, client)
        plan, tables, members, published, check = r2_plan(args.cache, client)
    out = {"schema": "scalp-faisabilite-30-v1", "status": "mesure préenregistrée ; règles des témoins inchangées ; simulation exclusive ; aucune promotion",
           "version": VERSION,
           "regles_de_marche": rules_src, "change": fx_src, "plancher_projet_eur": FLOOR_EUR, "conversion_eur_usdt": FX_FEE}
    # R2 annuel
    r2 = {"reglages": {y: label(plan.configs[k]) for y, k in sorted(plan.config_by_year.items())}, "controle_publication": check,
          "publie_courbe_multipliee": published_r2(plan, published), "scenarios": {}}
    for name, sc in SCENARIOS.items():
        res = replay_r2(plan, tables, members, fx, markets, sc)
        res.pop("curve")
        r2["scenarios"][name] = res
    flat = replay_r2(plan, tables, members, fx, markets, SCENARIOS["S0 sans contrainte"], in_eur=False)
    flat.pop("curve")
    r2["S0_sans_change"] = flat  # décomposition : convention du rejeu ordre par ordre, sans effet du change
    stress = replay_r2(plan, tables, members, fx, markets, SCENARIOS["S2 plateforme + plancher de 10 €"], cost_scale=2.0)
    stress.pop("curve")
    r2["S2_couts_doubles"] = stress
    r2["S2_par_capital"] = {f"{c:g} €": {k: v for k, v in replay_r2(plan, tables, members, fx, markets, SCENARIOS["S2 plateforme + plancher de 10 €"],
                                                                       capital_eur=c).items() if k != "curve"} for c in CAPITALS_EUR}
    out["r2_annuel"] = r2
    # R2 rapide
    cands, take, start, end = rapide_inputs(args.rapide_cache)
    out["r2_rapide"] = {f"{c:g} €": replay_rapide(cands, take, start, end, fx, c) for c in CAPITALS_EUR}
    out["cash"] = {"capital_final_eur": CAPITAL_EUR, "geometrique_hebdomadaire": 0.0, "drawdown_max": 0.0,
                   "ecart_au_palier_points": -TARGET_WEEK * 100}
    out["seconds"] = round(time.time() - t0)
    previous = json.loads(Path(args.out).read_text(encoding="utf-8")) if Path(args.out).exists() else None
    archives = dict(previous.get("archives", {})) if previous else {}
    if previous and previous.get("version", "1.0") != VERSION:  # l'autre version, conservée en entier
        archives[previous.get("version", "1.0")] = {k: v for k, v in previous.items() if k != "archives"}
    if archives:
        out["archives"] = archives
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    pick = lambda st: {k: st[k] for k in ("capital_final_eur", "geometrique_hebdomadaire", "drawdown_max")}  # noqa: E731
    summary = {"r2_annuel_publie": pick(r2["publie_courbe_multipliee"]),
               "r2_annuel": {n: {**pick(s["statistiques"]), "ordres": s["ordres"]} for n, s in r2["scenarios"].items()},
               "r2_annuel_S2_couts_doubles": pick(stress["statistiques"]),
               "r2_rapide": {k: {"transactions": v["transactions"], "refus": v["refus"], **pick(v["statistiques"])} for k, v in out["r2_rapide"].items()}}
    print(json.dumps(summary, ensure_ascii=False, default=float))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            engine = "faisabilite-30-v1" if VERSION == "1.0" else f"faisabilite-30-v{VERSION}"
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": engine, "kind": "result",
                                 **summary}, ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
