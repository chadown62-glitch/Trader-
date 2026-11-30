"""SM1 : décodeur des échanges Solana multi-segments, choix du témoin et coûts à la taille négociée (sans collecte).

Règles figées dans docs/scalp/smart-money-2026-11-29.md, sections 3.1 et 3.2 (#216, fusionnée). La revue de GPT Work
exigeait que les tests du décodeur passent avant toute collecte : ce module ne lit aucune donnée et n'ouvre aucune
connexion. Il recevra les lignes exportées de Dune (`dex_solana.trades`, une ligne par segment de route) une fois la
source autorisée par le propriétaire.

- Unité : le couple (tx_id, trader_id). On fait le bilan net du solde du signataire par mint sur tous les segments,
  jamais la somme des segments : un intermédiaire entièrement consommé (WSOL dans USDC → WSOL → jeton) disparaît.
- Achat : un seul jeton (mint hors SOL/WSOL et USDC) à variation nette positive ; dépense en USD = variation nette des
  mints de cotation, chacune valorisée au prix USD du segment qui la cède (ou la reçoit). Vente : l'inverse.
- Frais : la somme des `fee_usd` déclarés est rapprochée de l'écart entre les USD cédés et reçus ; un écart de plus de
  2 % (rapporté au plus grand des deux montants, au moins 0,01 USD) fait sortir la transaction, publiée.
- Exclusions comptées : jeton acheté et vendu dans la même transaction (aller-retour interne, ou route sans jeton net),
  plusieurs jetons à variation nette non nulle, segment sans prix, mint de cotation seul.
- Témoin : l'achat non qualifié du même jeton de 50 à 5 000 USD le plus proche dans le temps, à 10 minutes au plus ;
  à égalité, le montant le plus proche puis le tx_id le plus petit.
- Coûts par échange, à la taille réellement négociée : 0,3 % de frais du DEX, 1 % d'impact (plancher du simulateur),
  0,002 USD de réseau ; stress à coûts doublés.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from ..dmh import memecoin_simulator as ms

WSOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
QUOTES = frozenset({WSOL, USDC})
FEE_GAP_MAX = 0.02
EPS = 1e-12
WITNESS_WINDOW_S, WITNESS_MIN_USD, WITNESS_MAX_USD = 600, 50.0, 5000.0
DEX_FEE, IMPACT, NETWORK_USD = ms.DEX_FEE, 0.01, 0.002
EXCLUSIONS = ("aller_retour_interne", "plusieurs_jetons", "sans_jeton", "prix_absent", "frais_non_rapproches")


@dataclass(frozen=True)
class Trade:
    tx_id: str
    trader_id: str
    time: float          # secondes UTC (premier segment)
    side: str            # "achat" ou "vente"
    mint: str
    quantity: float      # variation nette du jeton (positive)
    usd: float           # dépense (achat) ou produit (vente) en USD, bilan net des mints de cotation
    fees_declared: float | None
    fee_gap: float | None


def _price(amount: float, usd) -> float | None:
    if usd is None or amount is None or amount <= 0:
        return None
    return float(usd) / float(amount)


def decode(rows) -> tuple[list[Trade], dict]:
    """``rows`` : segments exportés (tx_id, trader_id, block_time en secondes, token_bought_mint_address,
    token_bought_amount, token_sold_mint_address, token_sold_amount, amount_usd ; facultatifs : amount_usd_bought,
    amount_usd_sold pour les deux jambes d'un segment, fee_usd). Renvoie les échanges décodés et les exclusions."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["tx_id"], r["trader_id"])].append(r)
    trades, excluded = [], {k: 0 for k in EXCLUSIONS}
    excluded_tx = {k: [] for k in EXCLUSIONS}

    def drop(reason, key):
        excluded[reason] += 1
        excluded_tx[reason].append(list(key))

    for key, segs in sorted(groups.items()):
        net, bought, sold, usd_of, fees = defaultdict(float), defaultdict(float), defaultdict(float), defaultdict(float), []
        missing_price = False
        for s in segs:
            b, a = s["token_bought_mint_address"], float(s["token_bought_amount"])
            v, q = s["token_sold_mint_address"], float(s["token_sold_amount"])
            net[b] += a
            net[v] -= q
            bought[b] += a
            sold[v] += q
            ub, uv = s.get("amount_usd_bought", s.get("amount_usd")), s.get("amount_usd_sold", s.get("amount_usd"))
            if _price(a, ub) is None or _price(q, uv) is None:
                missing_price = True
                continue
            usd_of[("reçu", b)] += float(ub)  # prix moyen pondéré si le mint passe par plusieurs segments
            usd_of[("cédé", v)] += float(uv)
            if s.get("fee_usd") is not None:
                fees.append(float(s["fee_usd"]))
        price = {k: usd_of[k] / (bought[k[1]] if k[0] == "reçu" else sold[k[1]]) for k in usd_of}
        scale = {m: max(bought[m], sold[m], EPS) for m in net}
        moved = {m: x for m, x in net.items() if abs(x) > 1e-9 * scale[m]}
        tokens = [m for m in moved if m not in QUOTES]
        touched = [m for m in net if m not in QUOTES and bought[m] > 0 and sold[m] > 0]
        if missing_price:
            drop("prix_absent", key)
            continue
        if not tokens:
            drop("aller_retour_interne" if touched else "sans_jeton", key)
            continue
        if len(tokens) > 1:
            drop("plusieurs_jetons", key)
            continue
        t = tokens[0]
        if bought[t] > 0 and sold[t] > 0:
            drop("aller_retour_interne", key)
            continue
        side = "achat" if moved[t] > 0 else "vente"
        quote_usd = 0.0  # valeur nette cédée (achat) ou reçue (vente) en mints de cotation
        for m, x in moved.items():
            if m in QUOTES:
                p = price.get(("cédé", m)) if x < 0 else price.get(("reçu", m))
                quote_usd += -x * p if side == "achat" else x * p
        token_usd = abs(moved[t]) * (price[("reçu", t)] if side == "achat" else price[("cédé", t)])
        declared = sum(fees) if fees else None
        gap = None
        if declared is not None:
            implied = quote_usd - token_usd if side == "achat" else token_usd - quote_usd
            gap = abs(implied - declared) / max(abs(implied), declared, 0.01)
            if gap > FEE_GAP_MAX:
                drop("frais_non_rapproches", key)
                continue
        trades.append(Trade(key[0], key[1], float(min(s["block_time"] for s in segs)), side, t, abs(moved[t]), quote_usd,
                            declared, gap))
    return trades, {"echanges": len(trades), "exclusions": excluded, "transactions_exclues": excluded_tx}


def choose_witness(signal: Trade, candidates, qualified: set[str]) -> Trade | None:
    """Achat non qualifié du même jeton, 50 à 5 000 USD, à 10 minutes au plus du signal ; départage fixé a priori."""
    pool = [c for c in candidates if c.side == "achat" and c.mint == signal.mint and c.trader_id not in qualified
            and c.trader_id != signal.trader_id and WITNESS_MIN_USD <= c.usd <= WITNESS_MAX_USD
            and abs(c.time - signal.time) <= WITNESS_WINDOW_S and c.tx_id != signal.tx_id]
    if not pool:
        return None
    return min(pool, key=lambda c: (abs(c.time - signal.time), abs(c.usd - signal.usd), c.tx_id))


def swap_cost_usd(notional_usd: float, scale: float = 1.0) -> float:
    """Coût d'un échange à la taille réellement négociée : frais du DEX, impact au plancher du modèle, réseau."""
    return scale * (notional_usd * (DEX_FEE + IMPACT) + NETWORK_USD)


def round_trip_pct(stake_eur: float, eur_usd: float, scale: float = 1.0) -> float:
    """Aller-retour en part de la mise : 12 € à 1,10 USD/€ coûtent environ 2,63 %."""
    usd = stake_eur * eur_usd
    return 2 * swap_cost_usd(usd, scale) / usd
