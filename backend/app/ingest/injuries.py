""""Proveedores de lesiones. Interfaz común: fetch() -> lista de dicts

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
import re

from .api_football import ApiFootball, LEAGUE_IDS, season_for
from .base import SourceError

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

    def __init__(self, source_gate=None):
        self.source_gate = source_gate

    def fetch_reports(self, leagues=None, days: int = 2) -> list:
        """Return one scoped result per league/day, including empty and failed queries.

        This is an additive, offline-testable interface for future append-only
        persistence. The legacy fetch() contract remains a flat list and is
        still used by the current provider registry.
        """
        api = ApiFootball(source_gate=self.source_gate, source_name=self.name)
        values = _load("player_values.json", {}).get("SOC", {})
        reports = []
        for lg in leagues or LEAGUE_IDS:
            for d in range(days):
                day = dt.date.today() + dt.timedelta(days=d)
                scope = {
                    "sport": "SOC",
                    "league": lg,
                    "league_api_id": LEAGUE_IDS[lg],
                    "season": season_for(day),
                    "query_date": day.isoformat(),
                }
                try:
                    source_rows = api.injuries_on(lg, day)
                    if not isinstance(source_rows, list):
                        raise SourceError("API-Football injuries: response is not a list")
                    rows = []
                    for x in source_rows:
                        if not isinstance(x, dict):
                            raise SourceError("API-Football injuries: row is not an object")
                        rows.append({
                            "sport": "SOC",
                            "league": lg,
                            "team": x.get("team") or "",
                            "player": x.get("player") or "",
                            "team_api_id": x.get("team_api_id"),
                            "player_api_id": x.get("player_api_id"),
                            "fixture_api_id": x.get("fixture_api_id"),
                            "league_api_id": x.get("league_api_id", LEAGUE_IDS[lg]),
                            "season": x.get("season", scope["season"]),
                            "query_date": x.get("query_date", day.isoformat()),
                            "status_raw": x.get("type") or "",
                            "reason_raw": x.get("reason") or "",
                            "position": None,
                            "status": status_from_text(x.get("type") or "", x.get("reason") or ""),
                            "is_qb": False,
                            "value": float(values.get(x.get("player") or "", 0.0)),
                            "backup_value": None,
                        })
                    reports.append({
                        **scope,
                        "coverage_status": "empty_unknown" if not rows else "partial",
                        "result_count": len(rows),
                        "rows": rows,
                        
                    })
                except (SourceError, TypeError, ValueError, OverflowError, KeyError) as exc:
                    # Persist only a safe classification, never provider body text.
                    match = re.match(r"^HTTP ([0-9]{3})(?:\b|:)", str(exc)) if isinstance(exc, SourceError) else None
                    error_code = f"HTTP_{match.group(1)}" if match else "SOURCE_ERROR"
                    reports.append({
                        **scope,
                        "coverage_status": "provider_error",
                        "result_count": None,
                        "rows": [],
                        "error_code": error_code,
                    })
        return reports

    def fetch(self, leagues=None, days: int = 2) -> list:
        api = ApiFootball(source_gate=self.source_gate, source_name=self.name)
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
