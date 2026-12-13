"""API-Football v3 — estadísticas de equipo, xG (donde el plan lo incluya), córners, tarjetas, H2H y fixtures."""
from __future__ import annotations

from ...ingest.api_football import ApiFootball, LEAGUE_IDS
from ..base import BaseProvider


class ApiFootballStats(BaseProvider):
    name = "api_football"
    category = "stats"
    sports = ("SOC",)
    env_key = "api_football_key"

    def __init__(self):
        self.api = ApiFootball()

    def fetch(self, op: str = "last_fixtures", **p):
        """op: fixtures_between | last_fixtures | fixture_stats | h2h"""
        return {"op": op, "res": getattr(self.api, op)(**{k: v for k, v in p.items() if k not in ("sport",)})}

    def normalize(self, raw, **_):
        return raw["res"]              # ya normalizado por el cliente (ver ingest/api_football.py)

    def health_check(self) -> bool:
        return bool(self.api.http.get("status"))

    league_ids = LEAGUE_IDS
