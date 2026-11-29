"""Offline spot portfolio evaluator for paired SENTINELLE experiments. Python 3.12."""

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

D = Decimal
ZERO, ONE = D(0), D(1)


def number(v, lo=ZERO, hi=None):
    x = D(str(v))
    if not x.is_finite() or x < lo or (hi is not None and x > hi):
        raise ValueError(f"Valeur hors limites : {v}")
    return x


def positive(x):
    v = number(x)
    if not v:
        raise ValueError("Valeur positive attendue")
    return v


def instant(s):
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError(f"Fuseau absent : {s}")
    return t.astimezone(timezone.utc)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class EvidenceGap(Exception):
    pass


def load(path):
    raw = Path(path).read_bytes()
    return json.loads(raw, parse_float=D), sha(raw)
