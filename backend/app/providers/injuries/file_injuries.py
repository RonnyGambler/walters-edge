"""Último recurso: backend/app/data/injuries.json (edición manual o volcado de un proveedor licenciado)."""
from __future__ import annotations

from ...ingest.injuries import FileInjuries
from ..base import BaseProvider


class FileInjuryProvider(BaseProvider):
    name = "file_injuries"
    category = "injuries"
    sports = ("NBA", "NFL", "MLB", "SOC")

    def fetch(self, sport: str = "", **_):
        return [r for r in FileInjuries().fetch() if not sport or r.get("sport") == sport]

    def normalize(self, raw, **_):
        return raw

    def health_check(self) -> bool:
        return True
