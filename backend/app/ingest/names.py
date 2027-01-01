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


_SOCCER_EXPLICIT_ALIASES = {
    frozenset(("brighton", "brighton hove albion")),
}
_SQUAD_SUFFIXES = frozenset({
    "u18", "u19", "u21", "u23", "u 18", "u 19", "u 21", "u 23",
    "reserve", "reserves", "academy", "women", "ladies", "ii", "iii",
    "g league", "gleague",
})


def _squad_suffix(value: str) -> Optional[str]:
    tokens = clean(value).split()
    if not tokens:
        return None
    for width in (2, 1):
        if len(tokens) >= width:
            suffix = " ".join(tokens[-width:])
            if suffix in _SQUAD_SUFFIXES:
                return suffix
    return None


def resolve_team_name(name: str, candidates: Iterable[str], threshold: float = 0.72) -> tuple[Optional[str], str]:
    """Return (candidate, status): matched, ambiguous, or unmatched."""
    cn = clean(name)
    candidate_names = list(dict.fromkeys(candidates))

    exact = [c for c in candidate_names if cn == clean(c)]
    if len(exact) == 1:
        return exact[0], "matched"
    if len(exact) > 1:
        return None, "ambiguous"

    aliases = [
        c for c in candidate_names
        if frozenset((cn, clean(c))) in _SOCCER_EXPLICIT_ALIASES
    ]
    if len(aliases) == 1:
        return aliases[0], "matched"
    if len(aliases) > 1:
        return None, "ambiguous"

    best, score, tied = None, 0.0, False
    for c in candidate_names:
        cc = clean(c)
        left_suffix, right_suffix = _squad_suffix(cn), _squad_suffix(cc)
        if left_suffix != right_suffix and (left_suffix is not None or right_suffix is not None):
            continue
        r = difflib.SequenceMatcher(None, cn, cc).ratio()
        if r > score:
            best, score, tied = c, r, False
        elif r == score and r >= threshold:
            tied = True
    if score < threshold:
        return None, "unmatched"
    if tied:
        return None, "ambiguous"
    return best, "matched"


def best_match(name: str, candidates: Iterable[str], threshold: float = 0.72) -> Optional[str]:
    """Compatibility wrapper: return a unique match or None for ambiguity/no match."""
    candidate, status = resolve_team_name(name, candidates, threshold)
    return candidate if status == "matched" else None
