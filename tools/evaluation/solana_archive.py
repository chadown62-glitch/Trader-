"""Read-only inventory of the existing cloud SQLite snapshot. Does not run a scanner."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from sentinelle.dmh.memecoin_strategies import NAMES


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def inventory(path):
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        rows = [json.loads(r[0]) for r in db.execute("SELECT data FROM memecoin_journal ORDER BY revision")]
        state = json.loads(db.execute("SELECT value FROM meta WHERE key='memecoin:paper-session:v1'").fetchone()[0])
    valid = [(m, q) for r in rows for m, q in r["quotes"].items() if "price" in q and "error" not in q]
    signals = Counter(s for r in rows for e in r["evaluations"].values() for s in e["signals"])
    fills = Counter(f["strategy"] for r in rows for f in r["fills"])
    times = [r["ts"] for r in rows]
    gaps = [b-a for a,b in zip(times, times[1:])]
    return {"sha256_sqlite": hashlib.sha256(path.read_bytes()).hexdigest(),
            "evidence": "observed_quotes_paper_fills", "accounting_currency": "USD",
            "deposit": state.get("deposit", {"amount": 30, "currency": "USD"}),
            "curve_points": len(state["curve"]), "first_curve_utc": utc(state["curve"][0]["ts"]) if state["curve"] else None,
            "last_curve_utc": utc(state["curve"][-1]["ts"]) if state["curve"] else None,
            "journal_cycles": len(rows), "first_utc": utc(times[0]) if times else None,
            "last_utc": utc(times[-1]) if times else None, "min_gap_s": min(gaps, default=None), "max_gap_s": max(gaps, default=None),
            "usable_quotes": len(valid), "mints": len(set(m for m, _ in valid)),
            "quotes_per_mint": dict(Counter(m for m, _ in valid)),
            "evaluations": sum(len(r["evaluations"]) for r in rows),
            "strategies": {n: {"signals": signals[n], "paper_fills": fills[n]} for n in NAMES},
            "fills_in_snapshot": len(state["fills"]), "open_lots": len(state["positions"]), "cash_usd": state["cash"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sqlite", type=Path)
    print(json.dumps(inventory(parser.parse_args().sqlite), indent=2))
