"""Normalización de nombres de equipos entre proveedores y datos fijos de estadios (EE. UU.)."""
from __future__ import annotations

import difflib
import json
import os
import re
from typing import Iterable, Optional

_US = json.load(open(os.path.join(os.path.dirname(__file__), "..", "data", "us_teams.json"), encoding="utf-8"))

_NOISE = re.compile(r"\b(fc|cf|afc|sc|ac|as|us|ssc|acf|ud|rc|rcd|sk|fk|bk|calcio|club|de|the|1907|04|05|07)\b", re.I)


def clean(name: str) -> str:
    s = re.sub(r"[^\w\s]", " ", name.lower())
    s = _NOISE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def us_short(sport: str, full_name: str) -> Optional[str]:
    """'Kansas City Chiefs' -> 'Chiefs' (solo NFL/NBA/MLB)."""
    for short in _US.get(sport, {}):
        if full_name.lower().endswith(short.lower()):
            return short
    return None


def us_meta(sport: str, short: str) -> Optional[dict]:
    return _US.get(sport, {}).get(short)


def best_match(name: str, candidates: Iterable[str], threshold: float = 0.72) -> Optional[str]:
    """Empareja 'Brighton and Hove Albion' con 'Brighton' etc. Devuelve el candidato o None."""
    cn = clean(name)
    best, score = None, 0.0
    for c in candidates:
        cc = clean(c)
        if cn == cc:
            return c
        r = difflib.SequenceMatcher(None, cn, cc).ratio()
        if cn in cc or cc in cn:
            r = max(r, 0.85)
        if r > score:
            best, score = c, r
    return best if score >= threshold else None
