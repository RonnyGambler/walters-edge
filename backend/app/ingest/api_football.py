"""API-Football v3 (https://www.api-football.com/documentation-v3), api-sports.io.

Plan gratuito: 100 peticiones/día. Por eso las estadísticas por partido (xG, córners, tarjetas) se guardan en
`team_stats` y solo se piden los partidos nuevos; el resto va a caché. Si la API falla, el pipeline sigue con lo guardado.
El xG llega en /fixtures/statistics como "expected_goals" (no todas las ligas/partidos lo traen).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Optional

from ..config import settings
from .. import cache
from .base import HttpClient, SourceError

LEAGUE_IDS = {"epl": 39, "la_liga": 140, "serie_a": 135, "bundesliga": 78, "ligue_1": 61, "champions_league": 2}


def season_for(today: Optional[dt.date] = None) -> int:
    d = today or dt.date.today()
    return d.year if d.month >= 7 else d.year - 1


def _num(v) -> Optional[float]:
    try:
        return float(str(v).replace("%", ""))
    except (TypeError, ValueError):
        return None


class ApiFootball:
    name = "api_football"

    def __init__(self):
        self.http = HttpClient("https://v3.football.api-sports.io", headers={"x-apisports-key": settings.api_football_key},
                               min_interval=0.4)

    def _need_key(self):
        if not settings.api_football_key:
            raise SourceError("API_FOOTBALL_KEY no configurada")

    @staticmethod
    def _cache_ttl(path: str, params: dict) -> int:
        # Reutilizar respuestas para respetar el plan gratuito (100 llamadas/día).
        if path == "fixtures/statistics":
            return 30 * 86400                 # estadísticas de partidos finalizados: prácticamente inmutables
        if path == "injuries":
            return 6 * 3600                   # partes de lesiones: refresco máximo cada 6 h
        if path == "fixtures/headtohead":
            return 7 * 86400
        if path == "fixtures" and "team" in params and "last" in params:
            return 24 * 3600                  # últimos partidos completados del equipo
        if path == "fixtures" and "from" in params:
            return 6 * 3600                   # calendario y resultados del rango solicitado
        return 3600

    def _get(self, path: str, params: dict) -> list:
        self._need_key()
        payload = json.dumps({"path": path, "params": params}, sort_keys=True, default=str, separators=(",", ":"))
        key = "api_football:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
        hit = cache.get_json(key)
        if hit is not None:
            return hit
        budget = max(0, int(settings.api_football_daily_request_budget))
        day_key = f"api_football:requests:{dt.datetime.now(dt.timezone.utc):%Y%m%d}"
        used = int(cache.get_json(day_key) or 0)
        if budget and used >= budget:
            raise SourceError(f"API-Football: presupuesto diario agotado ({used}/{budget}); no se realiza la petición")
        if budget:
            cache.set_json(day_key, used + 1, 2 * 86400)  # cuenta antes de llamar; los fallos también consumen margen
        data = self.http.get(path, params)
        if data.get("errors"):
            raise SourceError(f"API-Football: {data['errors']}")
        response = data.get("response", [])
        cache.set_json(key, response, self._cache_ttl(path, params))
        return response

    def fixtures_between(self, league: str, d1: dt.date, d2: dt.date) -> list:
        res = self._get("fixtures", {"league": LEAGUE_IDS[league], "season": season_for(d1), "from": d1.isoformat(), "to": d2.isoformat()})
        return [self._fixture(x) for x in res]

    def last_fixtures(self, team_api_id: int, n: int = 10) -> list:
        res = self._get("fixtures", {"team": team_api_id, "last": n})
        return [self._fixture(x) for x in res if x["fixture"]["status"]["short"] in ("FT", "AET", "PEN")]

    def fixture_stats(self, fixture_id: int) -> dict:
        """{team_api_id: {'xg':..,'corners':..,'cards':..}}"""
        out = {}
        for t in self._get("fixtures/statistics", {"fixture": fixture_id}):
            st = {s["type"]: s["value"] for s in t.get("statistics", [])}
            yc, rc = _num(st.get("Yellow Cards")) or 0, _num(st.get("Red Cards")) or 0
            out[t["team"]["id"]] = {"xg": _num(st.get("expected_goals")), "corners": _num(st.get("Corner Kicks")),
                                    "cards": int(yc + rc) if st.get("Yellow Cards") is not None else None}
        return out

    def h2h(self, a_id: int, b_id: int, last: int = 10) -> list:
        res = self._get("fixtures/headtohead", {"h2h": f"{a_id}-{b_id}", "last": last})
        return [self._fixture(x) for x in res]

    def injuries_on(self, league: str, date: dt.date) -> list:
        res = self._get("injuries", {"league": LEAGUE_IDS[league], "season": season_for(date), "date": date.isoformat()})
        return [{"team_api_id": x["team"]["id"], "team": x["team"]["name"], "player": x["player"]["name"],
                 "type": x["player"].get("type") or "", "reason": x["player"].get("reason") or ""} for x in res]

    @staticmethod
    def _fixture(x: dict) -> dict:
        f, t, g = x["fixture"], x["teams"], x["goals"]
        return {
            "fixture_id": f["id"], "date": dt.datetime.fromisoformat(f["date"]), "city": (f.get("venue") or {}).get("city"),
            "status": f["status"]["short"],
            "home": t["home"]["name"], "home_api_id": t["home"]["id"], "away": t["away"]["name"], "away_api_id": t["away"]["id"],
            "home_goals": g["home"], "away_goals": g["away"],
        }
