"""Catálogo de copas y supercopas. SIN ids hardcodeados: el id se resuelve en tiempo de ejecución vía
`engine/competition_resolver.py` (GET /leagues?search=<name>&type=cup, filtrando por país) y se cachea.

Reglas del catálogo:
  * max_units = 1 en toda copa/supercopa (más bajo que el techo general de 3u).
  * neutral_venue=True en partidos únicos en sede neutral => home_advantage = 0.
  * rotation_risk se decide por ronda (rondas tempranas => riesgo de rotación => penaliza confianza y unidades).
  * Mercado: eliminatorias => "to_qualify" (clasifica) o "1x2_90" (90 min); "draw" solo como 1X2 a 90 min.
    Nunca se mezcla 1X2 con hándicap en el mismo pick.
  * Si el proveedor de cuotas no cubre la copa, el pick es "no disponible"; no se inventa ninguna línea.
"""
from __future__ import annotations

import re
from typing import Optional

COMPETITIONS = {
    "fa_cup":            {"name": "FA Cup",             "country": "England", "type": "cup", "neutral_venue": False, "neutral_rounds": ("final", "semi"), "max_units": 1.0, "knockout": True},
    "efl_cup":           {"name": "EFL Cup",            "country": "England", "type": "cup", "neutral_venue": False, "neutral_rounds": ("final",), "max_units": 1.0, "knockout": True, "aliases": ("Carabao Cup", "League Cup")},
    "community_shield":  {"name": "Community Shield",   "country": "England", "type": "cup", "neutral_venue": True,  "max_units": 1.0, "knockout": True, "aliases": ("FA Community Shield",), "super": True},
    "copa_del_rey":      {"name": "Copa del Rey",       "country": "Spain",   "type": "cup", "neutral_venue": False, "neutral_rounds": ("final",), "max_units": 1.0, "knockout": True, "also_for": ("laliga2",)},
    "supercopa_espana":  {"name": "Supercopa de España", "country": "Spain",  "type": "cup", "neutral_venue": True,  "max_units": 1.0, "knockout": True, "aliases": ("Super Cup",), "super": True},
    "uefa_super_cup":    {"name": "UEFA Super Cup",     "country": "World",   "type": "cup", "neutral_venue": True,  "max_units": 1.0, "knockout": True, "super": True},
    "us_open_cup":       {"name": "US Open Cup",        "country": "USA",     "type": "cup", "neutral_venue": False, "neutral_rounds": (), "max_units": 1.0, "knockout": True},
    "leagues_cup":       {"name": "Leagues Cup",        "country": "World",   "type": "cup", "neutral_venue": False, "neutral_rounds": (), "max_units": 1.0, "knockout": True},
    # Playoffs de la MLS: se tratan como eliminatoria. La API puede clasificarlos dentro de la liga (type=league):
    # api_type=None acepta ambos; si no aparece en /leagues la competición queda inactiva.
    "mls_cup_playoffs":  {"name": "MLS Cup Playoffs",   "country": "USA",     "type": "playoff", "api_type": None, "neutral_venue": False, "max_units": 1.0, "knockout": True},
}

# LaLiga Hypermotion no tiene copa propia: usa la Copa del Rey.
NO_OWN_CUP = {"laliga2": "copa_del_rey"}

_EARLY = re.compile(r"(preliminar|qualif|group|1st|2nd|3rd|4th|5th|first|second|third|fourth|round of (64|32|16)|1/(64|32|16)|round [1-4]\b|primera|segunda|tercera|dieciseisavos|treintaidosavos)", re.I)
_LATE = re.compile(r"(quarter|semi|final|cuartos|octavos)", re.I)
_NEUTRAL_ROUND = re.compile(r"final", re.I)
_SEMI = re.compile(r"semi", re.I)


def get(key: str) -> Optional[dict]:
    c = COMPETITIONS.get(key)
    return dict(c, key=key) if c else None


def is_cup(key: Optional[str]) -> bool:
    return bool(key) and key in COMPETITIONS


def max_units(key: Optional[str]) -> Optional[float]:
    c = COMPETITIONS.get(key or "")
    return c["max_units"] if c else None


def rotation_risk(key: str, round_name: Optional[str]) -> bool:
    """True en rondas tempranas (y si la ronda no se conoce, se asume riesgo: nunca se asume lo contrario)."""
    c = COMPETITIONS.get(key)
    if not c or c.get("super"):
        return False
    if not round_name:
        return True
    return not (_LATE.search(round_name) and not _EARLY.search(round_name))


def neutral_venue(key: str, round_name: Optional[str] = None) -> bool:
    """Supercopas y finales a partido único en sede neutral => True (home_advantage = 0)."""
    c = COMPETITIONS.get(key)
    if not c:
        return False
    if c.get("neutral_venue"):
        return True
    rounds = c.get("neutral_rounds") or ()
    if round_name and "final" in rounds and _NEUTRAL_ROUND.search(round_name) and not _SEMI.search(round_name):
        return True
    if round_name and "semi" in rounds and _SEMI.search(round_name):
        return True
    return False


def allowed_market(key: str, market: str, knockout_tie: bool = True) -> bool:
    """Mercados válidos en copa: 'to_qualify' (clasifica), '1x2_90' (90 min), 'draw'/'totals'. 'spread' solo si el proveedor
    ofrece hándicap ASIÁTICO explícito; aquí se rechaza para no mezclarlo con 1X2."""
    if key not in COMPETITIONS:
        return True
    return market in ("to_qualify", "1x2_90", "draw", "totals", "btts")
