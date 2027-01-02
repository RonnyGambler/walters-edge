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
from .base import HttpClient, SourceError, require_source_eligibility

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

    def __init__(self, source_gate=None, source_name: str | None = None):
        self.source_gate = source_gate
        self.name = source_name or type(self).name
        self.http = HttpClient("https://v3.football.api-sports.io", headers={"x-apisports-key": settings.api_football_key},
                               min_interval=0.4)

    def _authorize(self, path: str, params: dict):
        category = "injuries" if path == "injuries" else "stats"
        return require_source_eligibility(
            self.source_gate, provider=self, category=category,
            endpoint=f"/{path.lstrip('/')}", params=params,
        )

    @staticmethod
    def _source_cache_metadata(decision) -> dict:
        return {
            "source_id": decision.source_id,
            "catalog_version": decision.catalog_version,
            "contract_revision": decision.contract_revision,
        }

    @classmethod
    def _read_source_cache(cls, value, decision):
        if not isinstance(value, dict):
            return None
        if value.get("__wolfedge_source_cache_v1__") != cls._source_cache_metadata(decision):
            return None
        return value.get("payload")

    @classmethod
    def _write_source_cache(cls, payload, decision) -> dict:
        return {
            "__wolfedge_source_cache_v1__": cls._source_cache_metadata(decision),
            "payload": payload,
        }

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
        authorization = self._authorize(path, params)
        payload = json.dumps({"path": path, "params": params}, sort_keys=True, default=str, separators=(",", ":"))
        key = "api_football:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
        hit = self._read_source_cache(cache.get_json(key), authorization)
        if hit is not None:
            return hit
        budget = max(1, int(settings.api_football_daily_request_budget))
        day_key = f"budget:api_football:{dt.datetime.now(dt.timezone.utc):%Y%m%d}"
        if budget:
            try:
                reserved = cache.reserve_daily_budget(day_key, budget, 2 * 86400)
            except Exception as exc:
                raise SourceError("API-Football: no se pudo reservar presupuesto compartido; petición bloqueada") from exc
            if reserved is None:
                raise SourceError(f"API-Football: presupuesto diario agotado ({budget}/{budget}); no se realiza la petición")
        data = self.http.get(path, params)
        if data.get("errors"):
            raise SourceError(f"API-Football: {data['errors']}")
        response = data.get("response", [])
        cache.set_json(key, self._write_source_cache(response, authorization), self._cache_ttl(path, params))
        return response

    def _get_page(self, path: str, params: dict) -> dict:
        """Fetch and cache one raw API page while respecting the shared daily budget."""
        self._need_key()
        authorization = self._authorize(path, params)
        payload = json.dumps({"path": path, "params": params}, sort_keys=True,
                             default=str, separators=(",", ":"))
        key = "api_football_page:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
        hit = self._read_source_cache(cache.get_json(key), authorization)
        if hit is not None:
            return hit
        budget = max(1, int(settings.api_football_daily_request_budget))
        day_key = f"budget:api_football:{dt.datetime.now(dt.timezone.utc):%Y%m%d}"
        if budget:
            try:
                reserved = cache.reserve_daily_budget(day_key, budget, 2 * 86400)
            except Exception as exc:
                raise SourceError(
                    "API-Football: no se pudo reservar presupuesto compartido; "
                    "backfill bloqueado y reanudable"
                ) from exc
            if reserved is None:
                raise SourceError(
                    f"API-Football: presupuesto diario agotado ({budget}/{budget}); "
                    "backfill incompleto y reanudable"
                )
        data = self.http.get(path, params)
        if data.get("errors"):
            raise SourceError(f"API-Football: {data['errors']}")
        cache.set_json(key, self._write_source_cache(data, authorization), self._cache_ttl(path, params))
        return data

    def iter_fixture_pages(self, league: str, d1: dt.date, d2: dt.date,
                           season: int | None = None, *, start_page: int = 1,
                           expected_total_pages: int | None = None):
        """Yield normalized pages independently so a DB worker can checkpoint each page.

        The caller must persist each yielded page and its next-page cursor atomically.
        Resuming from a later page is safe when the caller uses fixture IDs as idempotency
        keys in the database and passes the previously observed total page count.
        """
        if league not in LEAGUE_IDS:
            raise SourceError(f"API-Football: competición no soportada ({league})")
        if (
            not isinstance(d1, dt.date) or isinstance(d1, dt.datetime)
            or not isinstance(d2, dt.date) or isinstance(d2, dt.datetime)
        ):
            raise ValueError("fixture date bounds must be calendar dates")
        if d2 < d1:
            raise ValueError("d2 must be on or after d1")
        if not isinstance(start_page, int) or isinstance(start_page, bool) or start_page < 1:
            raise ValueError("start_page must be a positive integer")
        if start_page > 1 and expected_total_pages is None:
            raise ValueError("resuming after page 1 requires expected_total_pages")
        if expected_total_pages is not None and (
            not isinstance(expected_total_pages, int)
            or isinstance(expected_total_pages, bool)
            or expected_total_pages < start_page
        ):
            raise ValueError("expected_total_pages must be >= start_page")
        selected_season = season if season is not None else season_for(d1)
        if not isinstance(selected_season, int) or isinstance(selected_season, bool) or selected_season < 2000:
            raise ValueError("season must be a valid four-digit start year")
        params = {
            "league": LEAGUE_IDS[league], "season": selected_season,
            "from": d1.isoformat(), "to": d2.isoformat(),
        }
        total_pages = expected_total_pages
        seen_ids = set()
        seen_signatures = set()
        page = start_page
        while total_pages is None or page <= total_pages:
            data = self._get_page("fixtures", {**params, "page": page})
            paging = data.get("paging") or {}
            current, reported_total = paging.get("current"), paging.get("total")
            if (
                not isinstance(current, int) or isinstance(current, bool)
                or not isinstance(reported_total, int) or isinstance(reported_total, bool)
            ):
                raise SourceError("API-Football: paginación ausente o inválida; no se puede certificar el backfill")
            if current != page or reported_total < 1 or (
                total_pages is not None and reported_total != total_pages
            ):
                raise SourceError("API-Football: metadatos de paginación inconsistentes")
            rows = data.get("response")
            if not isinstance(rows, list):
                raise SourceError("API-Football: response de fixtures no es una lista")
            signature = tuple(item.get("fixture", {}).get("id") for item in rows)
            if signature in seen_signatures:
                raise SourceError("API-Football: página repetida; backfill detenido")
            seen_signatures.add(signature)
            page_ids = [item.get("fixture", {}).get("id") for item in rows]
            if None in page_ids or len(page_ids) != len(set(page_ids)) or any(x in seen_ids for x in page_ids):
                raise SourceError("API-Football: fixtures duplicados o sin ID entre páginas")
            seen_ids.update(page_ids)
            total_pages = reported_total
            yield page, total_pages, [self._fixture(item) for item in rows]
            page += 1

    def _get_paginated(self, path: str, params: dict) -> list:
        """Compatibility helper: fetch all pages and fail closed on inconsistent metadata."""
        self._need_key()
        page = 1
        total_pages = None
        combined = []
        seen_ids = set()
        seen_signatures = set()
        while total_pages is None or page <= total_pages:
            data = self._get_page(path, {**params, "page": page})
            paging = data.get("paging") or {}
            current, reported_total = paging.get("current"), paging.get("total")
            if (
                not isinstance(current, int) or isinstance(current, bool)
                or not isinstance(reported_total, int) or isinstance(reported_total, bool)
            ):
                raise SourceError("API-Football: paginación ausente o inválida; no se puede certificar el backfill")
            if current != page or reported_total < 1 or (
                total_pages is not None and reported_total != total_pages
            ):
                raise SourceError("API-Football: metadatos de paginación inconsistentes")
            rows = data.get("response")
            if not isinstance(rows, list):
                raise SourceError("API-Football: response de fixtures no es una lista")
            signature = tuple(item.get("fixture", {}).get("id") for item in rows)
            if signature in seen_signatures:
                raise SourceError("API-Football: página repetida; backfill detenido")
            seen_signatures.add(signature)
            ids = [row.get("fixture", {}).get("id") for row in rows]
            if None in ids or len(ids) != len(set(ids)) or any(x in seen_ids for x in ids):
                raise SourceError("API-Football: fixtures duplicados o sin ID entre páginas")
            seen_ids.update(ids)
            combined.extend(rows)
            total_pages = reported_total
            page += 1
        return combined

    def fixtures_between(self, league: str, d1: dt.date, d2: dt.date,
                         season: int | None = None) -> list:
        return [
            fixture
            for _page, _total, fixtures in self.iter_fixture_pages(league, d1, d2, season)
            for fixture in fixtures
        ]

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
        rows = []
        for item in res:
            if not isinstance(item, dict) or not isinstance(item.get("team"), dict) or not isinstance(item.get("player"), dict):
                raise SourceError("API-Football: injury row is missing team/player identity")
            team = item["team"]
            player = item["player"]
            team_id = team.get("id")
            player_id = player.get("id")
            if (not isinstance(team_id, int) or isinstance(team_id, bool) or team_id <= 0
                    or not isinstance(player_id, int) or isinstance(player_id, bool) or player_id <= 0):
                raise SourceError("API-Football: injury row has invalid provider team/player ID")
            fixture = item.get("fixture")
            fixture_id = fixture.get("id") if isinstance(fixture, dict) else None
            if fixture_id is not None and (type(fixture_id) is not int or fixture_id <= 0):
                raise SourceError("API-Football: injury row has invalid provider fixture ID")
            rows.append({
                "team_api_id": team_id,
                "player_api_id": player_id,
                "fixture_api_id": fixture_id,
                "league_api_id": LEAGUE_IDS[league],
                "season": season_for(date),
                "query_date": date.isoformat(),
                "team": team.get("name") or "",
                "player": player.get("name") or "",
                "type": player.get("type") or "",
                "reason": player.get("reason") or "",
            })
        return rows

    @staticmethod
    def _fixture(x: dict) -> dict:
        f, t, g = x["fixture"], x["teams"], x["goals"]
        return {
            "fixture_id": f["id"], "date": dt.datetime.fromisoformat(f["date"]), "city": (f.get("venue") or {}).get("city"),
            "status": f["status"]["short"],
            "home": t["home"]["name"], "home_api_id": t["home"]["id"], "away": t["away"]["name"], "away_api_id": t["away"]["id"],
            "home_goals": g["home"], "away_goals": g["away"],
        }
