"""SportsDataIO — lesiones de respaldo (depth charts NFL/NBA/MLB). Clave en SPORTSDATA_KEY.

DEPENDENCIA NO VERIFICADA (rutas y campos según tu plan; el trial ofusca datos). ENGANCHE: falla de forma explícita
para que el registro pase al archivo local o a la caché. Implementa fetch/normalize con tu documentación.
"""
from __future__ import annotations

from ...ingest.base import SourceError
from ..base import BaseProvider


class SportsDataIOInjuries(BaseProvider):
    name = "sportsdata_injuries"
    category = "injuries"
    sports = ("NBA", "NFL", "MLB")
    env_key = "sportsdata_key"

    def fetch(self, **_):
        raise SourceError("SportsDataIO injuries: mapeo pendiente (ver docstring)")

    def normalize(self, raw, **_):
        return raw

    def health_check(self) -> bool:
        return False
