"""NHL Official API (api-web.nhle.com) — pública, sin clave.

Rutas usadas (no documentadas oficialmente por la NHL; las usa la comunidad — la forma de la respuesta puede cambiar):
  GET /v1/schedule/{YYYY-MM-DD}   → calendario de la semana que contiene la fecha (gameWeek[].games[])
  GET /v1/standings/now           → clasificación (standings[]: teamName, gamesPlayed, goalFor, goalAgainst, ...)
Corsi / Fenwick / PDO: NO vienen de esta API (no hay ruta verificada). Quedan como TODO: hasta tener fuente, el motor de hockey
marca esas métricas como no disponibles y baja la confianza; nunca se inventan.
El portero titular tampoco está aquí: TODO (Daily Faceoff exige revisar su robots.txt/ToS antes de cualquier scraping).
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from ...config import settings
from ...ingest.base import HttpClient
from ..base import BaseProvider


class NhlApi(BaseProvider):
    name = "nhl_api"
    category = "stats"
    sports = ("NHL",)
    env_key = ""          # sin clave

    def _http(self) -> HttpClient:
        return HttpClient(settings.nhl_api_base_url, min_interval=0.3)

    def fetch(self, kind: str = "schedule", date: Optional[str] = None, **_):
        if kind == "standings":
            return self._http().get("standings/now")
        return self._http().get(f"schedule/{date or dt.date.today().isoformat()}")

    def normalize(self, raw, kind: str = "schedule", **_):
        if kind == "standings":
            return [{"team": (t.get("teamName") or {}).get("default"), "gp": t.get("gamesPlayed"), "gf": t.get("goalFor"), "ga": t.get("goalAgainst")}
                    for t in (raw or {}).get("standings", [])]
        out = []
        for day in (raw or {}).get("gameWeek", []):
            for g in day.get("games", []):
                out.append({"ext_id": str(g.get("id")), "kickoff": g.get("startTimeUTC"), "state": g.get("gameState"),
                            "home": ((g.get("homeTeam") or {}).get("placeName") or {}).get("default", "") + " " + ((g.get("homeTeam") or {}).get("commonName") or {}).get("default", ""),
                            "away": ((g.get("awayTeam") or {}).get("placeName") or {}).get("default", "") + " " + ((g.get("awayTeam") or {}).get("commonName") or {}).get("default", ""),
                            "playoff": g.get("gameType") == 3})
        return out

    def health_check(self) -> bool:
        return bool(self._http().get("standings/now"))
