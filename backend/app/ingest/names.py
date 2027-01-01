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


def best_match(name: str, candidates: Iterable[str], threshold: float = 0.72) -> Optional[str]:
    """Match normalized labels and explicit aliases; abstain on ambiguity or squad variants."""
    cn = clean(name)
    # Materialize once: callers may provide a generator, and the candidate set
    # is inspected in several passes before fuzzy matching.
    candidate_names = list(dict.fromkeys(candidates))

    # A normalized exact match is authoritative only when it identifies one
    # distinct stored label. Noise-token removal can make different labels
    # normalize identically (for example, "Manchester City" and "Manchester
    # City FC"), so returning the first DB row would be nondeterministic.
    exact = [c for c in candidate_names if cn == clean(c)]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return None

    # Explicit aliases are lower priority than an exact normalized label, and
    # are also required to identify a single distinct canonical candidate.
    aliases = [
        c for c in candidate_names
        if frozenset((cn, clean(c))) in _SOCCER_EXPLICIT_ALIASES
    ]
    if len(aliases) == 1:
        return aliases[0]
    if len(aliases) > 1:
        return None

    best, score, tied = None, 0.0, False
    for c in candidate_names:
        cc = clean(c)
        left_suffix, right_suffix = _squad_suffix(cn), _squad_suffix(cc)
        if left_suffix != right_suffix and (left_suffix is not None or right_suffix is not None):
            continue
        # Do not boost substring containment: it made distinct clubs such as
        # Inter and Inter Milan appear to be the same canonical team.
        r = difflib.SequenceMatcher(None, cn, cc).ratio()
        if r > score:
            best, score, tied = c, r, False
        elif r == score and r >= threshold:
            tied = True
    return best if score >= threshold and not tied else None
