"""Memecoins — accélération organique de la demande avant l'emballement du prix (historique de marché centralisé).

Décision du propriétaire du 28 novembre 2026 : priorité memecoin, objectif expérimental +6 % géométrique net par semaine
sur le capital total, drawdown visé de 10 %, premier palier de 500 €. Expérience unique, préenregistrée avant calcul
(research/scalp-v1/trials.jsonl). Simulation exclusive, positions longues ou nulles, aucun levier, aucune promotion.

Données : archives d'une minute vérifiées de Binance au comptant (data.load_bars). Elles portent le volume et le volume
acheteur au marché (« taker buy ») de chaque minute ; on les agrège à l'heure. Univers : les six memecoins du moteur
rapide (DOGE, SHIB, PEPE, FLOKI, BONK, WIF), de leur première archive au 31 août 2026. Ce n'est PAS un historique de
pools Solana : c'est un marché centralisé liquide, seul historique autorisé qui porte le flux acheteur. L'univers a été
fixé en 2026 : biais de survie déclaré.

Événement, connu à la clôture de l'heure t (paramètres fixés a priori, jamais réglés) :
- volume de l'heure ≥ 3 × la médiane des volumes des 168 heures cotées précédentes ;
- part acheteuse au marché de l'heure ≥ 60 % ;
- variation de l'heure entre 0 % et +3 %, et variation sur 24 h ≤ +10 % : la demande accélère avant que le prix ne s'emballe.
Entrée à l'ouverture de l'heure cotée suivante.

Cinq sorties préenregistrées. Les ordres sont posés avant chaque heure ; une ouverture au-delà d'un seuil s'exécute à
l'ouverture ; le stop passe avant toute prise de bénéfice dans la même heure ; aucune exécution sur une heure non cotée.
- X1 sortie intégrale : clôture de la 24e heure, stop de protection à −10 % ;
- X2 progressive sensible aux frais : moitié vendue à +5 % net des frais aller-retour (tout est vendu si la moitié vaut
  moins que le plancher de 10 €), reste en stop suiveur à 10 % sous la plus haute clôture ; stop initial −10 % ; 72 h au plus ;
- X3 stop suiveur adaptatif : 3 ATR(24 h) sous la plus haute clôture, recalculé chaque heure ; 72 h au plus ;
- X4 protection des bénéfices : stop −8 % ; dès qu'une clôture atteint +6 %, stop au moins au point mort frais compris,
  puis suiveur à 8 % sous la plus haute clôture ; 72 h au plus ;
- X5 disparition de la demande organique : vente à l'ouverture suivante dès qu'une heure close pendant la détention a une
  part acheteuse < 50 % et un volume sous sa médiane de 168 h ; stop −10 % ; 72 h au plus.
Coûts : 0,125 % par côté (convention du dépôt), stress à 0,25 %.

Portefeuille de 30 € : une position à la fois sur l'ensemble des jetons. L'événement le plus ancien passe en premier ;
à heure égale, l'ordre alphabétique du jeton départage. 80 % du capital est engagé, 20 % restent en réserve de
liquidités ; un achat est refusé si la mise tombe sous le plancher de 10 €. Rendement géométrique hebdomadaire sur le
capital total, liquidités comprises ; drawdown sur l'équité marquée à chaque clôture horaire.

Jugement : test de permutation des signes par grappes jeton × semaine ISO, unilatéral, p = (1 + k) / (1 + B), avec Holm
sur six tests :
- rendement net moyen par transaction > 0, pour X1 à X5 ;
- écart > 0 entre le rendement brut à 24 h des événements et le rendement inconditionnel à 24 h du même jeton.
Règle de décision : une sortie n'est « candidate à une observation prospective fictive » que si elle remplit les quatre
conditions suivantes. Une candidate n'est pas une promotion.
- p de Holm < 5 % ;
- espérance nette > 0 à coûts doublés ;
- drawdown du portefeuille ≤ 10 % ;
- rendement géométrique hebdomadaire > 0.

Version 1.1 (réserve de la revue du 28 novembre sur c3af778, préenregistrée avant calcul) : une position encore ouverte à
la dernière heure de l'historique n'est plus exclue (l'exclusion dépendait d'une information postérieure à l'entrée : la
position ne se clôturait pas avant la fin des données) ; elle est vendue à la dernière clôture, frais compris, et
marquée comme clôture forcée. La version 1.0 reste rejouable (--version 1.0) et ses résultats sont archivés.

Version 1.2 (revue indépendante de GPT Work sur c3af778, préenregistrée avant calcul) : la valeur marquée à chaque clôture,
qui sert au drawdown, est la valeur liquidative nette (frais de vente déduits) ; l'empreinte des séries inclut le masque
des heures cotées ; une clôture forcée en fin d'historique indique si la dernière heure était cotée. Les versions 1.0 et
1.1 restent rejouables (--version) et leurs résultats sont archivés.

Version 1.3 (réexamen de GPT Work sur 54e86a8, préenregistrée avant calcul) : plus aucune vente en fin d'historique. Une
position sans sortie cotée reste ouverte ; le portefeuille distingue les liquidités, la marque indicative (dernière heure
cotée, frais de vente déduits, jamais encaissée) et la valeur réalisable indéterminée (dernière heure non cotée). Le
verdict de chaque sortie est publié sous trois conventions : marque indicative (principale), lot ouvert valant zéro (pire
cas) et exclusion (convention de la 1.0, pour comparaison), avec le nombre de lots ouverts. Versions 1.0 à 1.2 rejouables.

Lancement : python -m sentinelle.scalp.flux_memecoins --cache data/scalp-cache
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

TOKENS = {"DOGE": ("DOGEUSDT", "2021-01"), "SHIB": ("SHIBUSDT", "2021-05"), "PEPE": ("PEPEUSDT", "2023-05"),
          "FLOKI": ("FLOKIUSDT", "2023-05"), "BONK": ("BONKUSDT", "2023-12"), "WIF": ("WIFUSDT", "2024-03")}
LAST_MONTH, LAST_HOUR = "2026-08", "2026-08-31 23:00"
HOUR_MS, WEEK_H = 3_600_000, 168
VOLUME_JUMP, BUY_SHARE, HOUR_MOVE, DAY_MOVE_MAX = 3.0, 0.60, (0.0, 0.03), 0.10
FADING_SHARE = 0.50
SIDE, STRESS = 0.00125, 0.0025
CAPITAL_EUR, FLOOR_EUR, INVEST_SHARE = 30.0, 10.0, 0.80
TARGET_WEEK, TARGET_DD, ALPHA, BOOT, SEED = 0.06, 0.10, 0.05, 5000, 20261128
EXITS = ("X1_integrale", "X2_progressive", "X3_suiveur_adaptatif", "X4_protection", "X5_demande_disparue")
MAX_HOLD_H, X1_HOLD_H = 72, 24
# Traitement d'une position encore ouverte à la fin de l'historique, et valeur marquée pendant la détention :
# 1.0 exclut la position ; 1.1 la vend à la dernière clôture ; 1.2 marque en plus chaque heure à la valeur liquidative
# nette (frais de vente déduits) et inclut le masque des heures cotées dans l'empreinte des séries.
# 1.3 ne vend plus rien en fin d'historique : sans sortie cotée, le lot reste ouvert ; on distingue les liquidités, la
# marque indicative (dernière heure cotée) et la valeur réalisable indéterminée (dernière heure non cotée).
VERSIONS = {"1.0": "exclure", "1.1": "marquer", "1.2": "marquer_net", "1.3": "conserver_ouvert"}
VERSION = "1.3"
OPEN_STATUS = {True: "marque indicative", False: "valeur réalisable indéterminée"}
FIELDS = ("o", "h", "l", "c", "v", "tb", "cote")


def last_hour_ms() -> int:
    return int(pd.Timestamp(LAST_HOUR, tz="UTC").value // 10**6)


# -- données -----------------------------------------------------------------------------------------------------------
def hourly_flow(full: pd.DataFrame) -> pd.DataFrame:
    """Bougies d'une heure avec le volume et le volume acheteur au marché. Une heure sans aucune minute cotée reprend la
    clôture précédente, à volume nul, et porte cote = False : aucun signal ni aucune exécution sur elle."""
    d = full.dropna(subset=["o"])
    hour = (d["t"].to_numpy() // HOUR_MS) * HOUR_MS
    g = d.groupby(hour, sort=True)
    out = pd.DataFrame({"o": g["o"].first(), "h": g["h"].max(), "l": g["l"].min(), "c": g["c"].last(),
                        "v": g["v"].sum(), "tb": g["taker_buy"].sum()})
    grid = np.arange(out.index[0], out.index[-1] + HOUR_MS, HOUR_MS, dtype="int64")
    out = out.reindex(grid)
    out["cote"] = out["o"].notna()
    c = out["c"].ffill()
    for k in ("o", "h", "l"):
        out[k] = out[k].fillna(c)
    out["c"], out["v"], out["tb"] = c, out["v"].fillna(0.0), out["tb"].fillna(0.0)
    return out.rename_axis("t")


def load(cache, client) -> dict[str, pd.DataFrame]:
    """Séries horaires des six jetons, tirées des archives vérifiées ; l'agrégat horaire est mis en cache (.npz)."""
    out = {}
    for name, (symbol, first) in TOKENS.items():
        path = Path(cache) / f"{symbol}-1h-flux-{first}-{LAST_MONTH}.npz"
        if path.exists():
            z = np.load(path)
            out[name] = pd.DataFrame({k: z[k] for k in FIELDS}, index=pd.Index(z["t"], name="t"))
            continue
        full, _ = data.load_bars(symbol, first, LAST_MONTH, cache, client=client)
        frame = hourly_flow(full)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(path, t=frame.index.to_numpy(), **{k: frame[k].to_numpy() for k in FIELDS})
        out[name] = frame
    return out


def fingerprint(frame: pd.DataFrame, quoted_mask: bool = False) -> str:
    """Empreinte SHA-256 des séries ; depuis la version 1.2, le masque des heures cotées en fait partie."""
    cols = ["o", "h", "l", "c", "v", "tb"] + (["cote"] if quoted_mask else [])
    return hashlib.sha256(frame[cols].to_csv(float_format="%.17g", lineterminator="\n").encode()).hexdigest()


# -- caractéristiques causales (connues à la clôture de l'heure t) ------------------------------------------------------
def features(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    o, h, lo, c, v, tb = (frame[k].to_numpy(float) for k in ("o", "h", "l", "c", "v", "tb"))
    quoted = frame["cote"].to_numpy(bool)
    med = pd.Series(np.where(quoted, v, np.nan)).shift(1).rolling(WEEK_H, min_periods=WEEK_H // 2).median().to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        share = np.where(v > 0, tb / np.where(v > 0, v, 1.0), np.nan)
        hour_move = c / o - 1
        day_move = c / pd.Series(c).shift(24).to_numpy() - 1
    prev_c = np.r_[c[0], c[:-1]]
    tr = np.maximum(h, prev_c) - np.minimum(lo, prev_c)
    atr = pd.Series(tr).rolling(24, min_periods=24).mean().to_numpy()
    with np.errstate(invalid="ignore"):
        event = (quoted & (v >= VOLUME_JUMP * med) & (share >= BUY_SHARE) & (hour_move >= HOUR_MOVE[0])
                 & (hour_move <= HOUR_MOVE[1]) & (day_move <= DAY_MOVE_MAX) & np.isfinite(atr))
        fading = quoted & (share < FADING_SHARE) & (v < med)
    return {"t": frame.index.to_numpy(), "o": o, "h": h, "l": lo, "c": c, "atr": atr, "quoted": quoted,
            "event": event, "fading": fading}


# -- sorties ----------------------------------------------------------------------------------------------------------
def _next_quoted(q, i):
    while i < len(q) and not q[i]:
        i += 1
    return i


def run_exit(f: dict, k: int, policy: str, side: float, stake_eur: float = CAPITAL_EUR * INVEST_SHARE,
             end: str = VERSIONS[VERSION]) -> dict | None:
    """Une position achetée à l'ouverture de la première heure cotée ≥ k, pour une mise de 1. Renvoie :
    - le rendement net et les heures d'entrée et de sortie ;
    - les frais d'achat et de vente, en fraction de la mise ;
    - la valeur marquée à chaque clôture horaire, de l'entrée à la sortie, pour le drawdown.
    Une position encore ouverte à la fin des données est exclue (None) en version 1.0 (end="exclure") ; en versions 1.1
    et 1.2, elle est vendue à la dernière clôture, frais compris, avec « fin_historique » vrai ; en version 1.3
    (end="conserver_ouvert"), rien n'est vendu : « ouvert » est vrai, « rendement » vaut la marque indicative et
    « rendement_lot_ouvert_a_zero » ce qui est réellement encaissé."""
    o, h, lo, c, atr, q, fading = f["o"], f["h"], f["l"], f["c"], f["atr"], f["quoted"], f["fading"]
    n = len(c)
    k = _next_quoted(q, k)
    if k >= n:
        return None
    entry = o[k]
    unit = (1 - side) / entry  # quantité achetée pour une mise de 1, frais d'achat déduits
    state = {"held": 1.0, "cash": 0.0, "sell_fees": 0.0}  # quantité restante (part de l'achat) et produit encaissé

    def sell(price, share):
        qty = state["held"] * share
        state["cash"] += qty * unit * price * (1 - side)
        state["sell_fees"] += qty * unit * price * side
        state["held"] -= qty

    net = end in ("marquer_net", "conserver_ouvert")  # depuis la 1.2 : marque = valeur liquidative nette des frais de vente

    def mark(price):
        return state["cash"] + state["held"] * unit * price * ((1 - side) if net else 1.0)

    best, stage, pending, marks = entry, 0, False, []
    cap = k + (X1_HOLD_H if policy == "X1_integrale" else MAX_HOLD_H) - 1
    breakeven = entry / (1 - side) ** 2  # vente qui rend exactement la mise, frais d'achat et de vente compris
    target = 1.05 * breakeven  # +5 % net des frais aller-retour
    stop = {"X1_integrale": entry * 0.90, "X2_progressive": entry * 0.90, "X3_suiveur_adaptatif": entry - 3 * atr[k - 1],
            "X4_protection": entry * 0.92, "X5_demande_disparue": entry * 0.90}[policy]
    i = k
    while i < n:
        if not q[i]:
            marks.append(mark(c[i]))
            i += 1
            continue
        if pending or o[i] <= stop:  # vente décidée à la clôture précédente, ou ouverture sous le stop
            sell(o[i], 1.0)
            marks.append(state["cash"])
            break
        if lo[i] <= stop:
            sell(stop, 1.0)
            marks.append(state["cash"])
            break
        if policy == "X2_progressive" and stage == 0 and h[i] >= target:
            price = max(o[i], target)
            half_eur = 0.5 * state["held"] * unit * price * stake_eur
            sell(price, 0.5 if half_eur >= FLOOR_EUR else 1.0)
            stage = 1
            if state["held"] <= 1e-12:
                marks.append(state["cash"])
                break
        best = max(best, c[i])
        if policy == "X2_progressive" and stage == 1:
            stop = max(stop, best * 0.90)
        elif policy == "X3_suiveur_adaptatif" and np.isfinite(atr[i]):
            stop = max(stop, best - 3 * atr[i])
        elif policy == "X4_protection" and best >= entry * 1.06:
            stop = max(stop, breakeven, best * 0.92)
        if i >= cap:
            sell(c[i], 1.0)
            marks.append(state["cash"])
            break
        marks.append(mark(c[i]))
        if policy == "X5_demande_disparue" and fading[i]:
            pending = True
        i += 1
    else:
        if end == "exclure":
            return None  # version 1.0 : position non clôturée à la fin des données, exclue
        if end == "conserver_ouvert":  # version 1.3 : aucune vente sans sortie cotée ; le lot reste ouvert
            quoted_last = bool(q[n - 1])
            last_quote = int(np.flatnonzero(q[: n])[-1])
            value = mark(c[last_quote])  # dernière clôture cotée, frais de vente déduits ; jamais encaissée
            return {"entree": k, "sortie": n - 1, "rendement": value - 1.0, "rendement_lot_ouvert_a_zero": state["cash"] - 1.0,
                    "frais_achat": side, "frais_vente": state["sell_fees"], "marques": np.array(marks),
                    "fin_historique": True, "fin_historique_cotee": quoted_last, "ouvert": True,
                    "statut_fin": OPEN_STATUS[quoted_last], "liquidites": state["cash"], "quantite_restante": state["held"],
                    "valeur_lot_ouvert": value - state["cash"], "derniere_heure_cotee": last_quote}
        i = n - 1  # version 1.1 : vendue à la dernière clôture (cotée : la clôture d'une heure non cotée la reprend)
        sell(c[i], 1.0)
        marks[-1] = state["cash"]
        return {"entree": k, "sortie": i, "rendement": state["cash"] - 1.0, "frais_achat": side, "frais_vente": state["sell_fees"],
                "marques": np.array(marks), "fin_historique": True, "fin_historique_cotee": bool(q[i])}
    return {"entree": k, "sortie": i, "rendement": state["cash"] - 1.0, "frais_achat": side, "frais_vente": state["sell_fees"],
            "marques": np.array(marks), "fin_historique": False, "fin_historique_cotee": None}


# -- test ------------------------------------------------------------------------------------------------------------
def sign_flip_test(frame: pd.DataFrame, col: str, draws: int = BOOT, seed: int = SEED) -> dict:
    """Permutation des signes par grappe (colonne « code »), unilatérale (moyenne > 0). Sous H0, la somme de chaque grappe
    est symétrique autour de 0. p = (1 + k) / (1 + B), où k compte les tirages au moins aussi élevés que l'observation."""
    if frame.empty:
        return {"statistique": None, "tirages": draws, "tirages_au_moins_aussi_extremes": None, "p_unilaterale": 1.0, "grappes": 0, "evenements": 0}
    g = frame.groupby("code")[col]
    sums, n = g.sum().to_numpy(), int(g.count().sum())
    observed = float(sums.sum() / n)
    signs = np.random.default_rng(seed).choice((-1.0, 1.0), size=(draws, len(sums)))
    k = int((signs @ sums / n >= observed - 1e-15).sum())
    return {"methode": "permutation des signes par grappe jeton × semaine ISO (H0 : sommes de grappe symétriques autour de 0)",
            "statistique": observed, "tirages": draws, "tirages_au_moins_aussi_extremes": k, "p_unilaterale": (1 + k) / (1 + draws),
            "grappes": int(len(sums)), "evenements": n}


# -- mesures par événement ----------------------------------------------------------------------------------------------
def _week(t_ms) -> str:
    return pd.Timestamp(int(t_ms), unit="ms").strftime("%G-%V")


def study(feats: dict[str, dict], side: float = SIDE, end: str = VERSIONS[VERSION]) -> dict:
    """Par sortie : chaque événement d'un jeton, une position à la fois par jeton. Par événement : rendement brut à 24 h
    (ouverture t + 1 → clôture t + 24) et écart au rendement inconditionnel à 24 h du même jeton (toutes les heures)."""
    rows = {x: [] for x in EXITS}
    fwd = []
    for name in sorted(feats):
        f = feats[name]
        idx, t, c, o = np.flatnonzero(f["event"]), f["t"], f["c"], f["o"]
        base = float(np.mean(c[24:] / o[1:len(c) - 23] - 1)) if len(c) > 24 else float("nan")
        for x in EXITS:
            free = -1
            for i in idx:
                if i + 1 <= free:
                    continue
                r = run_exit(f, i + 1, x, side, end=end)
                if r is None:
                    continue
                opened = bool(r.get("ouvert", False))
                rows[x].append({"jeton": name, "t": int(t[i]), "code": f"{name}-{_week(t[i])}", "rendement": r["rendement"],
                                "frais": r["frais_achat"] + r["frais_vente"], "duree_h": int(r["sortie"] - r["entree"] + 1),
                                "fin_historique": r["fin_historique"], "ouvert": opened,
                                "rendement_lot_ouvert_a_zero": r["rendement_lot_ouvert_a_zero"] if opened else r["rendement"],
                                "statut_fin": r.get("statut_fin")})
                free = r["sortie"]
        for i in idx:
            if i + 24 < len(c):
                gross = c[i + 24] / o[i + 1] - 1
                fwd.append({"jeton": name, "t": int(t[i]), "code": f"{name}-{_week(t[i])}", "brut": gross, "ecart": gross - base})
    return {"par_sortie": rows, "a_24h": fwd}


def trade_metrics(rows: list[dict]) -> dict:
    x = np.array([r["rendement"] for r in rows])
    if not len(x):
        return {"transactions": 0, "esperance_nette": None}
    wins, losses = x[x > 0], x[x <= 0]
    years = sorted({pd.Timestamp(r["t"], unit="ms").year for r in rows})
    return {"transactions": int(len(x)), "esperance_nette": float(x.mean()), "mediane": float(np.median(x)),
            "part_gagnante": float((x > 0).mean()), "gain_moyen": float(wins.mean()) if len(wins) else 0.0,
            "perte_moyenne": float(losses.mean()) if len(losses) else 0.0,
            "profit_factor": float(wins.sum() / -losses.sum()) if losses.sum() < 0 else None,
            "pire": float(x.min()), "meilleur": float(x.max()), "duree_mediane_h": float(np.median([r["duree_h"] for r in rows])),
            "frais_moyens": float(np.mean([r["frais"] for r in rows])),
            "par_jeton": {j: {"transactions": int(sum(r["jeton"] == j for r in rows)),
                              "esperance_nette": float(np.mean([r["rendement"] for r in rows if r["jeton"] == j]))}
                          for j in sorted({r["jeton"] for r in rows})},
            "par_annee": {str(y): float(np.mean([r["rendement"] for r in rows if pd.Timestamp(r["t"], unit="ms").year == y])) for y in years}}


# -- portefeuille de 30 € ------------------------------------------------------------------------------------------------
def portfolio(feats: dict[str, dict], policy: str, side: float = SIDE, end: str = VERSIONS[VERSION]) -> dict:
    """Une position à la fois sur l'ensemble des jetons, 80 % du capital engagé, achat refusé sous 10 € ; équité
    marquée à chaque clôture horaire ; semaines (dimanche) sur le capital total, liquidités comprises."""
    events = sorted((int(f["t"][i]), name, int(i)) for name, f in feats.items() for i in np.flatnonzero(f["event"]))
    t0 = min(int(f["t"][0]) for f in feats.values())
    t1 = max(int(f["t"][-1]) for f in feats.values())
    hours = np.arange(t0, t1 + HOUR_MS, HOUR_MS, dtype="int64")
    equity = np.full(len(hours), np.nan)
    invested = np.zeros(len(hours), bool)
    wealth, free_from, filled, refused = CAPITAL_EUR, t0, 0, 0
    buy_fees = sell_fees = 0.0
    pnl, by_token, forced = [], {}, 0
    open_lot, tail = None, None
    for t, name, i in events:
        if t < free_from:
            continue
        stake = wealth * INVEST_SHARE
        if stake < FLOOR_EUR:
            refused += 1
            continue
        f = feats[name]
        r = run_exit(f, i + 1, policy, side, stake, end=end)
        if r is None:
            continue
        ha, hb = (int(np.searchsorted(hours, f["t"][j])) for j in (r["entree"], r["sortie"]))
        equity[filled:ha] = wealth
        equity[ha:hb + 1] = wealth - stake + stake * r["marques"]
        invested[ha:hb + 1] = True
        buy_fees += stake * r["frais_achat"]
        sell_fees += stake * r["frais_vente"]
        if r.get("ouvert"):  # version 1.3 : rien n'est encaissé ; le lot reste ouvert jusqu'à la fin des données
            open_lot = {"jeton": name, "entree_utc": pd.Timestamp(int(f["t"][r["entree"]]), unit="ms").strftime("%Y-%m-%d %H:%M"),
                        "mise_eur": float(stake), "liquidites_eur": float(wealth - stake + stake * r["liquidites"]),
                        "valeur_du_lot_eur": float(stake * r["valeur_lot_ouvert"]), "statut": r["statut_fin"],
                        "derniere_heure_cotee": bool(r["fin_historique_cotee"]),
                        "derniere_cotation_utc": pd.Timestamp(int(f["t"][r["derniere_heure_cotee"]]), unit="ms").strftime("%Y-%m-%d %H:%M")}
            filled, tail = hb + 1, float(equity[hb])
            invested[hb + 1:] = True
            break  # une position à la fois : aucun autre achat jusqu'à la fin des données
        forced += r["fin_historique"]
        gain = stake * r["rendement"]
        wealth += gain
        pnl.append(gain)
        by_token[name] = by_token.get(name, 0.0) + gain
        filled, free_from = hb + 1, int(f["t"][r["sortie"]]) + HOUR_MS
    equity[filled:] = wealth if tail is None else tail
    index = pd.to_datetime(hours, unit="ms")
    eq = pd.Series(equity, index=index)
    weekly = eq.resample("W-SUN").last()
    wr = weekly / weekly.shift(1).fillna(CAPITAL_EUR) - 1  # première semaine rapportée aux 30 € initiaux
    exposed = pd.Series(invested, index=index).resample("W-SUN").max().reindex(wr.index).fillna(False).astype(bool)
    n_weeks = len(wr)
    final = float(eq.iloc[-1])
    geo = float((final / CAPITAL_EUR) ** (1 / n_weeks) - 1) if n_weeks and final > 0 else -1.0
    dd = float((1 - eq / eq.cummax()).max())
    yearly = eq.groupby(eq.index.year).last()
    p = np.array(pnl)
    extra = {}
    if end == "conserver_ouvert":  # liquidités, marque indicative et valeur réalisable indéterminée, jamais confondues
        lot = open_lot["valeur_du_lot_eur"] if open_lot else 0.0
        quoted = bool(open_lot and open_lot["derniere_heure_cotee"])
        cash = open_lot["liquidites_eur"] if open_lot else float(wealth)
        zero = eq.copy()
        zero.iloc[-1] = cash  # sensibilité : le lot ouvert ne vaut rien à la fin
        extra = {"composition_finale_eur": {"liquidites": cash, "marque_indicative": lot if quoted else 0.0,
                                            "valeur_realisable_indeterminee": 0.0 if quoted or not open_lot else lot},
                 "lots_ouverts_fin_historique": int(open_lot is not None), "lot_ouvert_fin_historique": open_lot,
                 "sensibilite_lot_ouvert_a_zero": {
                     "capital_final_eur": cash,
                     "geometrique_hebdomadaire": float((cash / CAPITAL_EUR) ** (1 / n_weeks) - 1) if n_weeks and cash > 0 else -1.0,
                     "drawdown_max": float((1 - zero / zero.cummax()).max())}}
    return {**extra, "capital_final_eur": final, "capital_minimum_eur": float(eq.min()), "semaines": n_weeks,
            "geometrique_hebdomadaire": geo, "drawdown_max": dd,
            "transactions": int(len(p)), "clotures_forcees_fin_historique": int(forced), "achats_refuses_sous_10_eur": refused,
            "frais_eur": {"achat": buy_fees, "vente": sell_fees, "total": buy_fees + sell_fees},
            "semaines_positives": int((wr > 1e-12).sum()), "semaines_negatives": int((wr < -1e-12).sum()),
            "semaines_sans_position": int((~exposed).sum()), "part_du_temps_investie": float(invested.mean()),
            "esperance_eur": float(p.mean()) if len(p) else None,
            "profit_factor_eur": float(p[p > 0].sum() / -p[p < 0].sum()) if (p < 0).any() else None,
            "contribution_par_jeton_eur": {k: float(v) for k, v in sorted(by_token.items())},
            "rendement_par_annee": {str(y): float(v / prev - 1) for y, v, prev in zip(yearly.index, yearly.to_numpy(), np.r_[CAPITAL_EUR, yearly.to_numpy()[:-1]])},
            "semaines_pour_500_eur_au_rythme_mesure": float(np.log(500 / CAPITAL_EUR) / np.log1p(geo)) if geo > 0 else None,
            "cible_atteinte": bool(geo >= TARGET_WEEK and dd <= TARGET_DD),
            "ecart_a_la_cible_points": float((geo - TARGET_WEEK) * 100)}


CONVENTIONS = ("marque_indicative", "lot_ouvert_a_zero", "exclusion")


def _rows(rows: list[dict], convention: str) -> list[dict]:
    """Transactions selon la convention appliquée aux lots encore ouverts en fin d'historique (version 1.3)."""
    if convention == "exclusion":
        return [r for r in rows if not r["ouvert"]]
    if convention == "lot_ouvert_a_zero":
        return [{**r, "rendement": r["rendement_lot_ouvert_a_zero"]} for r in rows]
    return rows


def sensitivity(feats: dict[str, dict], base: dict, stress: dict, fwd: pd.DataFrame, exits: dict) -> dict:
    """Nombre de lots ouverts et verdict de chaque sortie sous trois conventions : marque indicative (principale), lot
    ouvert valant zéro (pire cas), exclusion (convention de la 1.0, biaisée, pour comparaison). Holm recalculé sur les six
    tests de chaque convention ; mêmes quatre conditions qu'au verdict principal."""
    out = {"lots_ouverts_par_sortie": {x: {"etude_par_jeton": int(sum(r["ouvert"] for r in base["par_sortie"][x])),
                                           "dont_derniere_heure_non_cotee": int(sum(r["ouvert"] and r["statut_fin"] == OPEN_STATUS[False]
                                                                                    for r in base["par_sortie"][x])),
                                           "portefeuille_30_eur": exits[x]["portefeuille_30_eur"]["lots_ouverts_fin_historique"]}
                                       for x in EXITS}}
    for conv in CONVENTIONS:
        ps = [sign_flip_test(pd.DataFrame(_rows(base["par_sortie"][x], conv)), "rendement")["p_unilaterale"] for x in EXITS]
        ps.append(sign_flip_test(fwd, "ecart")["p_unilaterale"])
        holm = essais.holm(ps)
        verdict = {}
        for j, x in enumerate(EXITS):
            e2 = trade_metrics(_rows(stress["par_sortie"][x], conv))["esperance_nette"]
            if conv == "exclusion":
                pf = portfolio(feats, x, SIDE, "exclure")
                geo, dd = pf["geometrique_hebdomadaire"], pf["drawdown_max"]
            else:
                pf = exits[x]["portefeuille_30_eur"]
                z = pf["sensibilite_lot_ouvert_a_zero"] if conv == "lot_ouvert_a_zero" else pf
                geo, dd = z["geometrique_hebdomadaire"], z["drawdown_max"]
            verdict[x] = {"p_unilaterale": float(ps[j]), "p_holm": float(holm[j]), "esperance_nette_couts_doubles": e2,
                          "geometrique_hebdomadaire": geo, "drawdown_max": dd,
                          "candidate": bool(holm[j] < ALPHA and (e2 or 0) > 0 and dd <= TARGET_DD and geo > 0)}
        out[conv] = verdict
    out["verdict_identique_sous_les_trois_conventions"] = {
        x: len({out[c][x]["candidate"] for c in CONVENTIONS}) == 1 for x in EXITS}
    return out


def evaluate(feats: dict[str, dict], version: str = VERSION) -> dict:
    end = VERSIONS[version]
    base, stress = study(feats, SIDE, end), study(feats, STRESS, end)
    tests = [{"test": f"rendement net moyen par transaction > 0 ({x})", **sign_flip_test(pd.DataFrame(base["par_sortie"][x]), "rendement")}
             for x in EXITS]
    fwd = pd.DataFrame(base["a_24h"])
    tests.append({"test": "rendement brut à 24 h des événements > rendement inconditionnel à 24 h du jeton", **sign_flip_test(fwd, "ecart")})
    for t, h in zip(tests, essais.holm([t["p_unilaterale"] for t in tests])):
        t["p_holm"], t["significatif_holm_5pct"] = float(h), bool(h < ALPHA)
    exits, candidates = {}, []
    for x, test in zip(EXITS, tests):
        m, ms = trade_metrics(base["par_sortie"][x]), trade_metrics(stress["par_sortie"][x])
        pf, pf2 = portfolio(feats, x, SIDE, end), portfolio(feats, x, STRESS, end)
        exits[x] = {**m, "esperance_nette_couts_doubles": ms["esperance_nette"], "portefeuille_30_eur": pf, "portefeuille_30_eur_couts_doubles": pf2}
        if end == "conserver_ouvert":
            exits[x]["lots_ouverts_fin_historique"] = int(sum(r["ouvert"] for r in base["par_sortie"][x]))
        elif end != "exclure":
            exits[x]["clotures_forcees_fin_historique"] = int(sum(r["fin_historique"] for r in base["par_sortie"][x]))
        if (test["significatif_holm_5pct"] and (ms["esperance_nette"] or 0) > 0 and pf["drawdown_max"] <= TARGET_DD
                and pf["geometrique_hebdomadaire"] > 0):
            candidates.append(x)
    extra = {"sensibilite_du_verdict": sensitivity(feats, base, stress, fwd, exits)} if end == "conserver_ouvert" else {}
    return {**extra, "evenements_par_jeton": {n: int(f["event"].sum()) for n, f in sorted(feats.items())},
            "a_24h": {"evenements": int(len(fwd)), "brut_moyen": float(fwd["brut"].mean()) if len(fwd) else None,
                      "ecart_moyen": float(fwd["ecart"].mean()) if len(fwd) else None},
            "sorties": exits, "tests": tests, "candidates_observation_prospective": candidates}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Memecoins : accélération organique de la demande (historique de marché centralisé, simulation)")
    ap.add_argument("--cache", default="data/scalp-cache")
    ap.add_argument("--out", default="research/scalp-v1/flux-memecoins-v1.json")
    ap.add_argument("--trials", default="research/scalp-v1/trials.jsonl")
    ap.add_argument("--version", choices=sorted(VERSIONS), default=VERSION)
    args = ap.parse_args(argv)
    t0 = time.time()
    with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as client:
        frames = {n: fr.loc[: last_hour_ms()] for n, fr in load(args.cache, client).items()}
    res = evaluate({n: features(fr) for n, fr in frames.items()}, args.version)
    series = {n: {"symbole": TOKENS[n][0], "debut": pd.Timestamp(int(fr.index[0]), unit="ms").strftime("%Y-%m-%d %H:%M"),
                  "fin": pd.Timestamp(int(fr.index[-1]), unit="ms").strftime("%Y-%m-%d %H:%M"), "heures": int(len(fr)),
                  "heures_cotees": int(fr["cote"].sum()), "sha256": fingerprint(fr, VERSIONS[args.version] in ("marquer_net", "conserver_ouvert"))}
              for n, fr in frames.items()}
    out = {"schema": "scalp-flux-memecoins-v1", "version": args.version, "fin_historique": VERSIONS[args.version],
           "status": "préenregistré ; historique de marché centralisé (Binance), pas de pools Solana ; simulation exclusive ; aucune promotion",
           "parametres": {"volume": VOLUME_JUMP, "part_acheteuse": BUY_SHARE, "variation_heure": list(HOUR_MOVE), "variation_24h_max": DAY_MOVE_MAX,
                          "part_acheteuse_disparition": FADING_SHARE, "cout_par_cote": SIDE, "stress": STRESS, "capital_eur": CAPITAL_EUR,
                          "part_engagee": INVEST_SHARE, "plancher_eur": FLOOR_EUR, "cible_hebdomadaire": TARGET_WEEK, "drawdown_vise": TARGET_DD,
                          "tirages": BOOT, "graine": SEED},
           "series": series, **res, "seconds": round(time.time() - t0)}
    previous = json.loads(Path(args.out).read_text(encoding="utf-8")) if Path(args.out).exists() else None
    archives = dict(previous.get("archives", {})) if previous else {}
    if previous and previous.get("version") != args.version:  # résultats de l'autre version conservés intégralement
        archives[previous["version"]] = {k: v for k, v in previous.items() if k != "archives"}
    if archives:
        out["archives"] = archives
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    summary = {x: {k: v["portefeuille_30_eur"][k] for k in ("geometrique_hebdomadaire", "drawdown_max", "transactions", "capital_final_eur")}
               | {"esperance_nette": v["esperance_nette"], "esperance_couts_doubles": v["esperance_nette_couts_doubles"]}
               for x, v in res["sorties"].items()}
    print(json.dumps({"sorties": summary, "tests": [(t["test"], t["p_unilaterale"], t["p_holm"]) for t in res["tests"]]}, ensure_ascii=False))
    if args.trials:
        with open(args.trials, "a", encoding="utf-8") as fh:
            engine = "flux-memecoins-v1" if args.version == "1.0" else f"flux-memecoins-v{args.version}"
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": engine, "kind": "result",
                                 "sorties": summary, "candidates": res["candidates_observation_prospective"],
                                 "tests": {t["test"]: {"k": t["tirages_au_moins_aussi_extremes"], "B": t["tirages"], "p_unilaterale": t["p_unilaterale"],
                                                       "p_holm": t["p_holm"]} for t in res["tests"]}},
                                ensure_ascii=False, default=float) + "\n")
    return out


if __name__ == "__main__":
    main()
