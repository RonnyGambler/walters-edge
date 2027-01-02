"""Lesiones de fútbol vía API-Football (/injuries). Automático con la misma clave de estadísticas."""
from __future__ import annotations

from ...ingest.injuries import ApiFootballInjuries
from ..base import BaseProvider


class ApiFootballInjuryProvider(BaseProvider):
    name = "api_football_injuries"
    category = "injuries"
    sports = ("SOC",)
    env_key = "api_football_key"

    def __init__(self):
        self.inner = ApiFootballInjuries()

    def endpoint_for(self, *, category: str, params: dict) -> str:
        return "/injuries"

    def fetch(self, **_):
        self.inner.source_gate = getattr(self, "source_gate", None)
        return self.inner.fetch()

    def normalize(self, raw, **_):
        return raw

    def health_check(self) -> bool:
        return bool(self.inner and __import__("app.ingest.api_football", fromlist=["ApiFootball"]).ApiFootball().http.get("status"))
