"""The Odds API v4 — spread para las seis ligas prioritarias con una región por deporte.

Ahorro de créditos: /sports es gratuito; cada snapshot cuesta 1 crédito (spreads × una región). La caché compartida limita a dos ciclos diarios.
"""
from __future__ import annotations

import datetime as dt

from ... import cache
from ...config import settings
from ...ingest.base import SourceError
from ...ingest.odds_api import SPORT_KEYS, OddsApi, spend_odds_credits
from ..base import BaseProvider, NormalizedMatch, OddsObservation


class TheOddsApi(BaseProvider):
    name = "odds_api"            # -> ODDS_API_RPS
    category = "odds"
    env_key = "odds_api_key"

    def __init__(self):
        self.api = OddsApi()

    def endpoint_for(self, *, category: str, params: dict) -> str:
        league = params.get("league")
        return f"/sports/{SPORT_KEYS.get(league, 'unsupported')}/odds"

    def _active(self) -> set:
        self.api.authorize_source("odds", "/sports", {})
        hit = cache.get_json("odds_active_sports")
        if hit is None:
            hit = [s["key"] for s in self.api.http.get("sports", {"apiKey": settings.odds_api_key}) if s.get("active")]
            cache.set_json("odds_active_sports", hit, 6 * 3600)
        return set(hit)

    def _spend(self, cost: int) -> None:
        spend_odds_credits(cost)

    def fetch(self, league: str, hours: int = 72, **_):
        if league not in SPORT_KEYS:
            raise SourceError(f"liga no soportada: {league}")
        self.api.source_gate = getattr(self, "source_gate", None)
        endpoint = f"/sports/{SPORT_KEYS[league]}/odds"
        region = "eu" if league != "nba" else "us"
        self.api.authorize_source("odds", endpoint, {
            "league": league, "regions": region, "markets": "spreads", "hours": hours,
        })
        if SPORT_KEYS[league] not in self._active():
            return []                                    # fuera de temporada: no gasta créditos
        # Una sola fuente de spread por liga: EU para fútbol y US para NBA.
        # El mismo snapshot lo consumen la ingesta tradicional y el motor activo.
        region = "eu" if league != "nba" else "us"
        self._spend(1)
        now = dt.datetime.now(dt.timezone.utc)
        return self.api.http.get(f"sports/{SPORT_KEYS[league]}/odds", {
            "apiKey": settings.odds_api_key, "regions": region, "markets": "spreads",
            "oddsFormat": "decimal", "dateFormat": "iso", "commenceTimeFrom": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commenceTimeTo": (now + dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")})

    def normalize(self, raw, league: str = "", **_):
        now = dt.datetime.now(dt.timezone.utc)
        out = []
        for ev in raw:
            normalized = self.api._normalize(ev)
            normalized["observations"] = [OddsObservation(**item) for item in normalized.get("observations", [])]
            out.append(NormalizedMatch(league=league, source=self.name, fetched_at=now, **normalized))
        return out

    def health_check(self) -> bool:
        return isinstance(self.api.http.get("sports", {"apiKey": settings.odds_api_key}), list)   # gratis
