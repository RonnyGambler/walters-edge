"""SportsDataIO — respaldo de estadísticas (https://sportsdata.io). Clave en SPORTSDATA_KEY.

DEPENDENCIA NO VERIFICADA: las rutas y campos dependen del plan/deporte contratado; este adaptador es un ENGANCHE
que falla de forma explícita (SourceError) para que el registro pase a la caché u otro proveedor. Añade aquí el
mapeo cuando tengas acceso a la documentación de tu cuenta.
"""
from __future__ import annotations

from ...ingest.base import SourceError
from ..base import BaseProvider


class SportsDataIOStats(BaseProvider):
    name = "sportsdata"
    category = "stats"
    env_key = "sportsdata_key"

    def fetch(self, **p):
        raise SourceError("SportsDataIO stats: mapeo pendiente (ver docstring)")

    def normalize(self, raw, **_):
        return raw

    def health_check(self) -> bool:
        return False
