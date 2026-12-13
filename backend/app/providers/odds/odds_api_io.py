"""Odds-API.io v3 — cuotas de respaldo (https://docs.odds-api.io). Autenticación: ?apiKey=
Endpoints documentados: GET /events?sport=&limit=, GET /odds?eventId=&bookmakers=, GET /sports (sin clave).

DEPENDENCIA NO VERIFICADA: la documentación pública que pude leer no muestra el esquema JSON de /odds, así que
normalize() solo acepta la forma que reconozco y, si no coincide, devuelve [] y deja un log `schema_unverified`
(no inventa cuotas). Ajusta `_parse_event` cuando tengas una respuesta real de tu plan.
"""
from __future__ import annotations

import datetime as dt

from ...config import settings
from ...ingest.base import HttpClient
from ...logs import logj
from ..base import BaseProvider, NormalizedMatch

SPORT_SLUG = {"epl": "football", "la_liga": "football", "serie_a": "football", "bundesliga": "football",
              "ligue_1": "football", "champions_league": "football", "nba": "basketball", "nfl": "american-football",
              "mlb": "baseball"}          # slugs por verificar con GET /sports


class OddsApiIo(BaseProvider):
    name = "odds_api_io"
    category = "odds"
    env_key = "odds_api_io_key"

    def __init__(self):
        self.http = HttpClient("https://api.odds-api.io/v3", min_interval=0.5)

    def fetch(self, league: str, hours: int = 72, **_):
        if league not in SPORT_SLUG:
            return []
        return self.http.get("events", {"apiKey": settings.odds_api_io_key, "sport": SPORT_SLUG[league], "limit": 100})

    def normalize(self, raw, league: str = "", **_):
        out = []
        events = raw if isinstance(raw, list) else []
        for ev in events:
            try:
                out.append(NormalizedMatch(ext_id=str(ev["id"]), league=league, home=ev["home"], away=ev["away"],
                                           kickoff=dt.datetime.fromisoformat(str(ev["date"]).replace("Z", "+00:00")),
                                           markets={}, source=self.name, fetched_at=dt.datetime.now(dt.timezone.utc)))
            except (KeyError, ValueError, TypeError):
                logj("warn", "schema_unverified", provider=self.name)
                return []
        # Solo calendario: sin cuotas hasta verificar el esquema de /odds. El pipeline ignora partidos sin mercados.
        return out

    def health_check(self) -> bool:
        return isinstance(self.http.get("sports"), (list, dict))        # no requiere clave
