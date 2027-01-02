"""Resultados históricos de NFL / NBA / MLB con API-Sports (american-football, basketball, baseball).

IMPORTANTE: los IDs de liga y el formato de temporada de abajo deben verificarse en la documentación de cada API
(https://api-sports.io/documentation) antes de producción. El parser es tolerante: si un campo no existe, ese partido se omite.
Alternativa si no quieres esta fuente: The Odds API /scores guarda 3 días por ciclo y el histórico se acumula en tu base de datos.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from ..config import settings
from .base import HttpClient, SourceError, require_source_eligibility

CFG = {
    "NFL": {"base": "https://v1.american-football.api-sports.io", "league": 1},
    "NBA": {"base": "https://v1.basketball.api-sports.io", "league": 12},
    "MLB": {"base": "https://v1.baseball.api-sports.io", "league": 1},
}


def season_for(sport: str, today: Optional[dt.date] = None) -> str:
    d = today or dt.date.today()
    if sport == "NBA":
        y = d.year if d.month >= 9 else d.year - 1
        return f"{y}-{y + 1}"
    if sport == "NFL":
        return str(d.year if d.month >= 8 else d.year - 1)
    return str(d.year if d.month >= 3 else d.year - 1)


def _provider_team_id(value) -> str | None:
    """Keep a provider team ID namespaced as data; never infer it from a team name."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    normalized = str(value).strip()
    return normalized or None


class ApiSports:
    name = "api_sports"

    def __init__(self, source_gate=None):
        self.source_gate = source_gate

    def finished_games(self, sport: str) -> list:
        key = settings.api_sports_key or settings.api_football_key
        if not key:
            raise SourceError("API_SPORTS_KEY no configurada")
        c = CFG[sport]
        params = {"league": c["league"], "season": season_for(sport)}
        require_source_eligibility(
            self.source_gate, provider=self, category="results",
            endpoint="/games", params={"sport": sport, **params},
        )
        http = HttpClient(c["base"], headers={"x-apisports-key": key}, min_interval=0.5)
        data = http.get("games", params)
        out = []
        for g in data.get("response", []):
            try:
                gid = g.get("game", {}).get("id") or g.get("id")
                when = g.get("game", {}).get("date", {}).get("date") or g.get("date")
                if isinstance(when, dict):
                    when = when.get("date")
                teams, scores = g["teams"], g["scores"]
                hs, as_ = scores["home"]["total"], scores["away"]["total"]
                if hs is None or as_ is None:
                    continue
                home_id = _provider_team_id(teams["home"].get("id"))
                away_id = _provider_team_id(teams["away"].get("id"))
                out.append({
                    "ext_id": f"as-{sport}-{gid}",
                    "provider": self.name,
                    "home": teams["home"]["name"],
                    "away": teams["away"]["name"],
                    "home_provider_team_id": home_id,
                    "away_provider_team_id": away_id,
                    "kickoff": dt.datetime.fromisoformat(str(when).replace("Z", "+00:00")),
                    "home_score": int(hs),
                    "away_score": int(as_),
                })
            except (KeyError, TypeError, ValueError):
                continue
        return out
