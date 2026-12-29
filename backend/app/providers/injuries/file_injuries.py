"""Último recurso: backend/app/data/injuries.json (edición manual o volcado de un proveedor licenciado)."""
from __future__ import annotations

from ...ingest.injuries import FileInjuries
from ...ingest.base import SourceError
from ..base import BaseProvider


class FileInjuryProvider(BaseProvider):
    name = "file_injuries"
    category = "injuries"
    sports = ("NBA", "NFL", "MLB", "SOC")

    def fetch(self, sport: str = "", **_):
        rows = [r for r in FileInjuries().fetch() if not sport or r.get("sport") == sport]
        if not rows:
            raise SourceError(f"archivo local de lesiones vacío para {sport or 'todos los deportes'}; no equivale a confirmar que no hay lesionados")
        return rows

    def normalize(self, raw, **_):
        return raw

    def health_check(self) -> bool:
        try:
            return bool(self.fetch())
        except SourceError:
            return False
