"""OpenFoot API — respaldo de xG por disparo (https://sportsapis.dev/apis/openfoot-api: plan gratis 5.000 req/mes).

DEPENDENCIA NO VERIFICADA: no encontré la URL base ni el esquema REST en documentación pública (solo el servidor
MCP `openfoot-mcp`, que expone health/match_xg/league_xg/quota con la clave OPENFOOT_API_KEY). Por eso este
adaptador es un ENGANCHE: `fetch` lanza SourceError hasta que se configure OPENFOOT_BASE_URL y se mapeen los campos
con tu documentación de cliente. No se inventan endpoints.
"""
from __future__ import annotations

import os

from ...ingest.base import HttpClient, SourceError
from ..base import BaseProvider


class OpenFootStats(BaseProvider):
    name = "openfoot"
    category = "stats"
    sports = ("SOC",)
    env_key = "openfoot_key"

    def _http(self) -> HttpClient:
        base = os.environ.get("OPENFOOT_BASE_URL", "")
        if not base:
            raise SourceError("OPENFOOT_BASE_URL no configurada (URL base no verificada en documentación pública)")
        from ...config import settings
        return HttpClient(base, headers={"Authorization": f"Bearer {settings.openfoot_key}"}, min_interval=0.5)

    def fetch(self, **p):
        raise SourceError("OpenFoot: mapeo de endpoints pendiente (ver docstring)")

    def normalize(self, raw, **_):
        return raw

    def health_check(self) -> bool:
        return bool(self._http().get("health"))     # ruta por verificar
