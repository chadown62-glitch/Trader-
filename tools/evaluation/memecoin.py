"""Audit paired Solana paper engine traces on the common UTC grid, in EUR. No network access."""
import argparse
import json
from decimal import Decimal, DecimalException
from pathlib import Path

from .common import EvidenceGap, instant, load, number, positive

D = Decimal
NAMES = ("sniper", "momentum", "dip_hunter", "whale_tail")
COSTS = ("network", "dex", "impact", "spread_fx", "other")
WEEK = D(604800)


def seconds(start, end):
    return D(str((end - start).total_seconds()))


def receipt(row, now, max_age, observed):
    age = seconds(instant(row["received_at"]), now)
    if not 0 <= age <= max_age or not row.get("ref"):
        raise EvidenceGap("Horodatage ou provenance manquant, futur ou périmé")
    if observed and row.get("status") != "no_route":
        for field in ("fx", "cost"):
            if (not row.get(field + "_ref") or not 0 <= seconds(
                    instant(row[field + "_received_at"]), now) <= max_age):
                raise EvidenceGap("Change ou frais sans preuve contemporaine")


def liquidation(positions, marks, cash, now, age, scale, observed):
    """Bid for each exact remaining lot, including the cost of a separate exit."""
    nav, unsellable, exit_costs = cash, set(), D(0)
    for key, units in positions.items():
        matches = [m for m in marks[key] if positive(m["quantity"]) == units]
        if len(matches) != 1:
            raise EvidenceGap("Un devis unique est requis pour la quantité restante")
        mark = matches[0]
        receipt(mark, now, age, observed)
        if mark["status"] == "no_route":
            unsellable.add(key)
            continue
        if mark["status"] != "quoted":
            raise EvidenceGap("Valeur de liquidation indisponible")
        gross = number(mark["mid_value_eur"])
        costs = sum(number(mark["costs_eur"][k]) for k in COSTS) * scale
        net = max(D(0), gross - costs)
        nav += net
        exit_costs += min(costs, gross)
        if not net:
            unsellable.add(key)
    return nav, unsellable, exit_costs


def audit(market, trace, fingerprint):
    if (market["version"] != 1 or trace["version"] != 1 or trace["market_sha256"] != fingerprint
            or market["chain"] != "solana" or market["evidence"] not in ("synthetic", "observed")
            or not market["source_ref"] or not trace["protocol_id"] or not trace["producer"]):
        raise ValueError("Marché, protocole ou provenance incompatible")
    scale = trace["cost_scale"]
    active = trace["strategies"]
    if (type(scale) is not int or scale not in (1, 2) or len(active) != len(set(active))
            or not set(active) <= set(NAMES)):
        raise ValueError("Scénario ou stratégies invalides")
    frames, steps = market["frames"], trace["steps"]
    if len(frames) != len(steps) or len(frames) < 2 or steps[0]["orders"]:
        raise ValueError("Grille incomplète ou ordre à l'ouverture")
    start = previous = instant(frames[0]["time"])
    cash = peak = nav = D(30)
    drawdown = locked = unavailable_seconds = exit_costs = D(0)
    costs = dict.fromkeys(COSTS, D(0))
    positions, opening, unsellable, ever_unsellable = {}, {}, set(), set()
    first_target = None
    fill_count = 0
    observed = market["evidence"] == "observed"
    age = positive(market["max_age_seconds"])

    def observe(marks):
        nonlocal peak, drawdown, first_target, exit_costs
        value, blocked, exit_costs = liquidation(positions, marks, cash, now, age, scale, observed)
        peak = max(peak, value)
        drawdown = max(drawdown, 1 - value / peak)
        if value >= 500 and first_target is None:
            first_target = frame["time"]
        ever_unsellable.update(opening[k] for k in blocked)
        return value, blocked

    consumed_receipts = set()
    for i, (frame, step) in enumerate(zip(frames, steps)):
        now = instant(frame["time"])
        if (i and now <= previous) or now != instant(step["time"]):
            raise ValueError("Horloge commune invalide")
        dt = seconds(previous, now)
        locked += dt * len(positions)
        unavailable_seconds += dt * len(unsellable)
        nav, unsellable = observe(frame["marks"])
        used_quotes = set()
        for order in step["orders"]:
            if order["quote_id"] in used_quotes:
                raise ValueError("Même devis exécuté deux fois")
            used_quotes.add(order["quote_id"])
            side, strategy, mint = order["side"], order["strategy"], order["asset"]
            key = strategy + "/" + mint
            if side not in ("buy", "sell") or strategy not in active or mint not in market["universe"]:
                raise ValueError("Ordre hors mandat")
            decided = instant(order["decided_at"])
            if decided >= now or not order["used_at"] or any(instant(t) > decided for t in order["used_at"].values()):
                raise ValueError("Ordre non causal")
            quote = frame["executions"][order["quote_id"]]
            receipt(quote, now, age, observed)
            if quote.get("status") != "quoted":
                raise EvidenceGap("Aucune route exécutable confirmée")
            if (instant(quote["received_at"]) <= decided or quote["asset"] != mint or quote["side"] != side
                    or positive(order["quantity"]) != positive(quote["quantity"])):
                raise EvidenceGap("Devis incompatible avec la décision ou la quantité")
            units = positive(quote["quantity"])
            # Local quote IDs can recur for distinct receipts across observations.
            receipt_key = (quote["ref"], instant(quote["received_at"]), mint, side, units)
            if receipt_key in consumed_receipts:
                raise ValueError("Reçu de devis déjà exécuté")
            consumed_receipts.add(receipt_key)
            mid = positive(quote["mid_value_eur"])
            fees = {k: number(quote["costs_eur"][k]) * scale for k in COSTS}
            charge = sum(fees.values())
            if side == "buy":
                reserve = number(market["settings"]["reserve_fraction"], hi=D(1))
                if not reserve or cash - mid - charge < nav * reserve:
                    raise ValueError("Réserve de liquidités du protocole non respectée")
                if nav <= peak * D(".9") or key in positions or mid + charge > cash:
                    raise ValueError("Achat incompatible avec le frein, le lot existant ou le cash")
                cash -= mid + charge
                opening[key] = (key, i, order["quote_id"])
                positions[key] = units
            else:
                if units > positions.get(key, 0) or mid <= charge:
                    raise ValueError("Vente non finançable ou supérieure au lot")
                cash += mid - charge
                positions[key] -= units
                if not positions[key]:
                    del positions[key]
            for k in COSTS:
                costs[k] += fees[k]
            fill_count += 1
            nav, unsellable = observe(frame["post_marks"][order["quote_id"]])
        previous = now
    duration = seconds(start, previous)
    weekly = (nav / 30) ** (WEEK / duration) - 1
    return {"status": "measured", "final_eur": nav, "net_total_return": nav / 30 - 1,
            "net_geometric_week": weekly, "max_drawdown": drawdown, "peak_eur": peak,
            "first_500_eur": first_target, "weekly_target_met_descriptive": weekly >= D(".06") and drawdown <= D(".10"), "costs_paid_eur": costs, "terminal_exit_cost_eur": exit_costs,
            "fills": fill_count, "ever_unsellable_lots": len(ever_unsellable),
            "open_units": positions, "locked_lot_hours": locked / 3600,
            "unsellable_lot_hours": unavailable_seconds / 3600, "cash_eur": cash}


def compare(market, digest, traces):
    results = {}
    protocols = {(s["protocol_id"], s["producer"]) for s in traces}
    if len(protocols) != 1:
        raise ValueError("Comparaison appariée exigeant un seul protocole et producteur")
    for trace in traces:
        key = (trace["cost_scale"], frozenset(trace["strategies"]))
        if key in results:
            raise ValueError("Scénario en double")
        try:
            results[key] = audit(market, trace, digest)
        except (KeyError, EvidenceGap, DecimalException) as exc:
            results[key] = {"status": "indeterminate", "reason": str(exc)}
    runs = {}
    for scale in (1, 2):
        def get(names):
            return results.get((scale, frozenset(names)), {"status": "indeterminate", "reason": "trace manquante"})
        full = get(NAMES)
        marginal = {}
        for name in NAMES:
            without = get(set(NAMES) - {name})
            marginal[name] = (full["final_eur"] - without["final_eur"]
                              if full["status"] == without["status"] == "measured" else None)
        runs[str(scale)] = {"portfolio": full, "without": {n: get(set(NAMES) - {n}) for n in NAMES},
                            "standalone": {n: get([n]) for n in NAMES}, "marginal_eur": marginal}
    return {"evidence": market["evidence"], "source_ref": market["source_ref"], "market_sha256": digest,
            "protocol_id": traces[0]["protocol_id"], "producer": traces[0]["producer"], "runs": runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", type=Path)
    parser.add_argument("traces", type=Path, nargs="+")
    args = parser.parse_args()
    market, digest = load(args.market)
    inputs = [load(path) for path in args.traces]
    result = compare(market, digest, [s for s, _ in inputs])
    result["trace_sha256"] = [h for _, h in inputs]
    print(json.dumps(result, default=str, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
