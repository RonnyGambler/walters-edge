"""Resuelve dinámicamente el id de cada copa/supercopa con GET /leagues?search=<nombre>&type=cup (API-Football) y lo cachea.

Si no se resuelve (sin clave, sin resultados o sin coincidencia de país/tipo), la competición queda INACTIVA: nunca se inventa un id.
La parte de selección es una función pura (`pick_league`) para poder probarla sin red.
"""
from __future__ import annotations

import unicodedata
from typing import Callable, Optional

from ..config import competitions as C

TTL = 30 * 86400
NEG_TTL = 6 * 3600          # un fallo se recuerda poco tiempo


def _norm(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s or "") if unicodedata.category(ch) != "Mn").lower().strip()


def pick_league(entries: list, comp: dict) -> Optional[dict]:
    """entries = respuesta de /leagues (lista de {league:{id,name,type}, country:{name}}). Filtra por país y tipo; devuelve el mejor o None."""
    want_names = {_norm(comp["name"])} | {_norm(a) for a in comp.get("aliases", ())}
    want_type = comp.get("api_type", "cup" if comp.get("type") == "cup" else None)
    best = None
    for e in entries or []:
        lg, ct = (e.get("league") or {}), (e.get("country") or {})
        if want_type and _norm(lg.get("type")) != want_type:
            continue
        if _norm(ct.get("name")) != _norm(comp["country"]):
            continue
        name = _norm(lg.get("name"))
        exact = name in want_names
        if not exact and not any(w in name for w in want_names):
            continue
        if lg.get("id") is None:
            continue
        cand = {"id": int(lg["id"]), "name": lg.get("name"), "type": lg.get("type"), "country": ct.get("name"), "exact": exact}
        if best is None or (cand["exact"] and not best["exact"]):
            best = cand
    return best


def resolve(key: str, fetch: Callable[[str, dict], list], cache_get=None, cache_set=None) -> Optional[dict]:
    """fetch(path, params) -> lista `response` de la API. Devuelve {'id',...} o None (competición inactiva)."""
    comp = C.get(key)
    if not comp:
        return None
    ck = f"comp_id:{key}"
    if cache_get:
        hit = cache_get(ck)
        if hit is not None:
            return hit or None                      # {} = fallo reciente
    found = None
    for term in (comp["name"],) + tuple(comp.get("aliases", ())):
        params = {"search": term}
        if comp.get("api_type", "cup" if comp.get("type") == "cup" else None):
            params["type"] = "cup"
        # A valid empty/mismatched catalog means unresolved; provider failures
        # and unexpected resolver bugs must propagate instead of being cached as
        # a negative competition lookup.
        found = pick_league(fetch("leagues", params), comp)
        if found:
            break
    if cache_set:
        cache_set(ck, found or {}, TTL if found else NEG_TTL)
    return found


def resolve_all(fetch, cache_get=None, cache_set=None) -> dict:
    return {k: resolve(k, fetch, cache_get, cache_set) for k in C.COMPETITIONS}


def resolve_live() -> dict:
    """Usa el cliente y la caché reales de la app (import perezoso para no cargar red en los tests)."""
    from .. import cache
    from ..ingest.api_football import ApiFootball
    from ..providers import registry
    af = ApiFootball(source_gate=registry.source_gate)
    return resolve_all(lambda p, q: af._get(p, q), cache.get_json, cache.set_json)
