"""Proveedores de lesiones. Interfaz común: fetch() -> lista de dicts

    {"sport", "team" (nombre), "player", "position", "status", "is_qb", "value", "backup_value"}

* ApiFootballInjuries: fútbol (API-Football /injuries). Automático.
* FileInjuries: NFL/NBA/MLB desde backend/app/data/injuries.json. NO es automático: es el punto de enganche para un
  proveedor con licencia (SportsDataIO, Sportradar, etc.). Para cambiar de proveedor solo hay que añadir otra clase
  con el mismo método `fetch` y registrarla en INJURY_PROVIDERS.
* `value` (0..3 para jugadores de campo; valor del titular para QB) viene de data/player_values.json, que tú mantienes.
"""
from __future__ import annotations

import datetime as dt
import json
import os

from .api_football import ApiFootball, LEAGUE_IDS

_DATA = os.path.join(os.path.dirname(__file__), "..", "data")


def _load(name: str, default):
    try:
        with open(os.path.join(_DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def status_from_text(kind: str, reason: str = "") -> str:
    t = f"{kind or ''} {reason or ''}".strip().lower()
    if not t:
        return "unknown"
    if "doubt" in t:
        return "doubtful"
    if "question" in t or "day to day" in t:
        return "questionable"
    if "probable" in t:
        return "probable"
    if any(term in t for term in ("missing fixture", "out", "injur", "suspend", "unavailable", "not available", "absent")):
        return "out"
    return "unknown"


class ApiFootballInjuries:
    name = "api_football_injuries"

    def fetch(self, leagues=None, days: int = 2) -> list:
        api = ApiFootball()
        values = _load("player_values.json", {}).get("SOC", {})
        out = []
        for lg in leagues or LEAGUE_IDS:
            for d in range(days):
                day = dt.date.today() + dt.timedelta(days=d)
                for x in api.injuries_on(lg, day):
                    out.append({"sport": "SOC", "league": lg, "team": x["team"], "player": x["player"],
                                "team_api_id": x["team_api_id"], "player_api_id": x["player_api_id"],
                                "fixture_api_id": x.get("fixture_api_id"), "league_api_id": x["league_api_id"],
                                "season": x["season"], "query_date": x["query_date"],
                                "status_raw": x["type"], "reason_raw": x["reason"],
                                "position": None,
                                "status": status_from_text(x["type"], x["reason"]), "is_qb": False,
                                "value": float(values.get(x["player"], 0.0)), "backup_value": None})
        return out


class FileInjuries:
    name = "file_injuries"

    def fetch(self, **_) -> list:
        rows = _load("injuries.json", [])
        pv = _load("player_values.json", {})
        for r in rows:
            r.setdefault("is_qb", (r.get("position") or "").upper() == "QB")
            r.setdefault("value", float(pv.get(r.get("sport", ""), {}).get(r["player"], 0.0)))
            r.setdefault("backup_value", None)
        return rows


INJURY_PROVIDERS = [ApiFootballInjuries(), FileInjuries()]
