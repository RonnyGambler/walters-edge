import datetime as dt
import hashlib
import json
import os
from ..config import settings
from ..ingest.base import ProviderConfigurationError, ProviderResponseError, ProviderTransportError, ProviderUnavailable
from dataclasses import dataclass
from typing import Optional

TTL = {"fixtures": 600, "leagues": 30 * 86400, "injuries": 7200, "players": 86400, "odds": 300, "sports": 86400, "weather": 21600, "geo": 90 * 86400, "xg": 86400}


def env(*names):
    for n in names:
        if os.environ.get(n):
            return os.environ[n]
    return ""


_MEM = {}


def _cache():
    try:
        from .. import cache
        return cache.get_json, cache.set_json
    except Exception:       # sin BD/Redis (p. ej. GitHub Actions): caché en memoria, el cliente sigue funcionando
        return (lambda k: _MEM.get(k)), (lambda k, v, ttl=0: _MEM.__setitem__(k, v))


class Base:
    name = ""
    base = ""
    budget = None

    def __init__(self, cache=None, client=None, timeout=12.0, key=None, source_gate=None):
        self.cg, self.cs = cache if cache else _cache()
        self.client, self.timeout, self._key = client, timeout, key
        self.source_gate = source_gate

    def _authorize_source(self, path, params, kind):
        if not callable(self.source_gate):
            raise ProviderUnavailable(f"{self.name}: source eligibility gate is not configured")
        try:
            decision = self.source_gate(
                provider=self, category=kind, endpoint=path,
                params=dict(params or {}), intended_use="derived_data",
            )
        except Exception as exc:  # noqa: BLE001 - policy errors fail closed
            raise ProviderUnavailable(f"{self.name}: source eligibility check failed") from exc
        if not getattr(decision, "eligible", False):
            reasons = getattr(decision, "reasons", ()) or ("source_not_eligible",)
            raise ProviderUnavailable(f"{self.name}: source is not eligible ({'; '.join(reasons)})")
        metadata = {
            "source_id": getattr(decision, "source_id", None),
            "catalog_version": getattr(decision, "catalog_version", None),
            "contract_revision": getattr(decision, "contract_revision", None),
        }
        if not all(isinstance(value, str) and value.strip() for value in metadata.values()):
            raise ProviderUnavailable(f"{self.name}: source audit metadata is incomplete")
        return metadata

    def _cached_payload(self, key, metadata):
        hit = self.cg(key)
        if not isinstance(hit, dict) or hit.get("__wolfedge_source_cache_v1__") != metadata:
            return None
        return hit.get("payload")

    def _store_payload(self, key, payload, metadata, ttl):
        self.cs(key, {"__wolfedge_source_cache_v1__": metadata, "payload": payload}, ttl)

    def key(self):
        return self._key if self._key is not None else ""

    def headers(self):
        return {}

    def spend(self, path=None, params=None, kind=None):
        if not self.budget:
            return True
        n, per = self.budget
        k = f"budget:{self.name}:{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d' if per == 'day' else '%Y%m')}"
        if self.name == "api_football" and per == "day":
            # All API-Football adapters share the same atomic reservation.
            from .. import cache
            return cache.reserve_daily_budget(k, n, 2 * 86400) is not None
        used = self.cg(k) or 0
        if used >= n:
            return False
        self.cs(k, used + 1, 2 * 86400 if per == "day" else 40 * 86400)
        return True

    async def get(self, path, params, kind, url=None):
        # Eligibility precedes cache access and budget reservation.
        authorization = self._authorize_source(path, params, kind)
        payload = json.dumps({"path": path, "params": params or {}}, sort_keys=True, default=str, separators=(",", ":"))
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        ck = f"http:{self.name}:{digest}"
        hit = self._cached_payload(ck, authorization)
        if hit is not None:
            return hit
        if not self.spend(path=path, params=params, kind=kind):
            return None
        try:
            import httpx
            c = self.client or httpx.AsyncClient(timeout=self.timeout)
            try:
                r = await c.get(url or (self.base + path), params=params, headers=self.headers())
            finally:
                if not self.client:
                    await c.aclose()
            if r.status_code != 200:
                return None
            j = r.json()
        except Exception:  # noqa: BLE001
            return None
        if isinstance(j, dict) and j.get("errors"):
            return None
        self._store_payload(ck, j, authorization, TTL[kind])
        return j

    async def get_typed(self, path, params, kind, url=None):
        """Strict request path; eligibility precedes cache and budget side effects."""
        authorization = self._authorize_source(path, params, kind)
        payload = json.dumps({"path": path, "params": params or {}}, sort_keys=True, default=str, separators=(",", ":"))
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        ck = f"http:{self.name}:{digest}"
        hit = self._cached_payload(ck, authorization)
        if hit is not None:
            return hit
        if not self.spend(path=path, params=params, kind=kind):
            raise ProviderUnavailable(f"{self.name}: request budget exhausted")
        import httpx
        c = self.client or httpx.AsyncClient(timeout=self.timeout)
        try:
            try:
                response = await c.get(url or (self.base + path), params=params, headers=self.headers())
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise ProviderTransportError(f"{self.name}: transport failure: {exc}") from exc
        finally:
            if not self.client:
                await c.aclose()
        if response.status_code == 429 or response.status_code >= 500:
            raise ProviderTransportError(f"{self.name}: HTTP {response.status_code}")
        if response.status_code in (401, 403):
            raise ProviderConfigurationError(f"{self.name}: credentials rejected (HTTP {response.status_code})")
        if response.status_code >= 400:
            raise ProviderResponseError(f"{self.name}: HTTP {response.status_code}: {response.text[:120]}")
        try:
            data = response.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise ProviderResponseError(f"{self.name}: invalid JSON response: {exc}") from exc
        if isinstance(data, dict) and data.get("errors"):
            raise ProviderResponseError(f"{self.name}: API response contains errors")
        self._store_payload(ck, data, authorization, TTL[kind])
        return data

    def out(self, data, ok=True):
        return {"data": data, "source": self.name, "data_completeness": bool(ok and data)}


class ApiFootballClient(Base):
    name, base = "api_football", "https://v3.football.api-sports.io"

    @property
    def budget(self):
        # Comparte el mismo contador diario con app.ingest.api_football.ApiFootball.
        return (max(1, int(settings.api_football_daily_request_budget)), "day")

    def key(self):
        return self._key if self._key is not None else env("APIFOOTBALL_KEY", "API_FOOTBALL_KEY")

    def headers(self):
        return {"x-apisports-key": self.key()}

    async def _r(self, path, params, kind):
        if not self.key():
            raise ProviderConfigurationError("api_football: API key is not configured")
        response = await self.get_typed(path, params, kind)
        data = response.get("response") if isinstance(response, dict) else None
        if not isinstance(data, list):
            raise ProviderResponseError("api_football: response field must be a list")
        return self.out(data)

    async def fixtures(self, date, league=None, season=None):
        p = {"date": date}
        if league:
            p.update(league=league, season=season)
        return await self._r("/fixtures", p, "fixtures")

    async def leagues(self, search, typ="cup"):
        return await self._r("/leagues", {"search": search, "type": typ}, "leagues")

    async def injuries(self, fixture):
        return await self._r("/injuries", {"fixture": fixture}, "injuries")

    async def players(self, team, season):
        return await self._r("/players", {"team": team, "season": season}, "players")

    async def odds(self, fixture):
        return await self._r("/odds", {"fixture": fixture}, "fixtures")


class TheOddsApiClient(Base):
    name, base = "the_odds_api", "https://api.the-odds-api.com/v4"

    def spend(self, path=None, params=None, kind=None):
        # /sports es gratuito; todas las consultas de mercados comparten el contador global.
        if str(path or "").strip("/") == "sports":
            return True
        from ..ingest.base import SourceError
        from ..ingest.odds_api import spend_odds_credits
        params = params or {}
        markets = [x for x in str(params.get("markets") or "h2h").split(",") if x]
        regions = [x for x in str(params.get("regions") or "us").split(",") if x]
        try:
            spend_odds_credits(len(markets) * len(regions))
            return True
        except SourceError:
            return False

    def key(self):
        return self._key if self._key is not None else env("ODDS_API_KEY")

    async def sports(self):
        if not self.key():
            raise ProviderConfigurationError("the_odds_api: API key is not configured")
        data = await self.get_typed("/sports", {"apiKey": self.key()}, "sports")
        if not isinstance(data, list):
            raise ProviderResponseError("the_odds_api: sports catalog must be a list")
        return self.out(data)

    async def spreads(self, sport_key, regions="us"):
        if not self.key():
            return None
        j = await self.get(f"/sports/{sport_key}/odds", {"apiKey": self.key(), "regions": regions, "markets": "spreads", "oddsFormat": "decimal"}, "odds")
        if not isinstance(j, list):
            return None
        from ..ingest.odds_api import OddsApi
        events = []
        for event in j:
            try:
                normalized = OddsApi._normalize(event)
                market = normalized["markets"].get("spread")
                if market is None:
                    continue
                events.append({
                    "home": normalized["home"], "away": normalized["away"],
                    "commence": normalized["kickoff"], "line": market["line"],
                    "price_home": market["price_home"], "price_away": market["price_away"],
                    "books": market["n_books"], "fetched_at": market["fetched_at"],
                })
            except (KeyError, TypeError, ValueError):
                continue
        return self.out(events)


class OpenMeteoClient(Base):
    name, base = "open_meteo", "https://api.open-meteo.com/v1"

    async def geocode(self, city):
        data = await self.get_typed(
            "/search", {"name": city, "count": 1, "language": "en"}, "geo",
            url="https://geocoding-api.open-meteo.com/v1/search",
        )
        if not isinstance(data, dict):
            raise ProviderResponseError("open_meteo: geocoding response must be an object")
        results = data.get("results", [])
        if not isinstance(results, list):
            raise ProviderResponseError("open_meteo: geocoding results must be a list")
        if not results:
            return None
        first = results[0]
        if not isinstance(first, dict):
            raise ProviderResponseError("open_meteo: geocoding result must be an object")
        try:
            lat, lon = float(first["latitude"]), float(first["longitude"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderResponseError("open_meteo: geocoding coordinates are invalid") from exc
        return self.out({"lat": lat, "lon": lon})

    async def at(self, lat, lon, when):
        d = when.astimezone(dt.timezone.utc)
        data = await self.get_typed(
            "/forecast",
            {"latitude": round(lat, 3), "longitude": round(lon, 3),
             "hourly": "temperature_2m,wind_speed_10m,precipitation",
             "start_date": d.strftime("%Y-%m-%d"), "end_date": d.strftime("%Y-%m-%d"),
             "timezone": "UTC"},
            "weather",
        )
        if not isinstance(data, dict) or not isinstance(data.get("hourly"), dict):
            raise ProviderResponseError("open_meteo: forecast hourly payload is invalid")
        hourly = data["hourly"]
        index = d.hour
        try:
            temp = hourly["temperature_2m"][index]
            wind = hourly["wind_speed_10m"][index]
            precip = hourly["precipitation"][index]
        except (KeyError, TypeError, IndexError) as exc:
            raise ProviderResponseError("open_meteo: forecast hourly arrays are incomplete") from exc
        if temp is None:
            return None
        try:
            temp, wind, precip = float(temp), float(wind), float(precip)
        except (TypeError, ValueError) as exc:
            raise ProviderResponseError("open_meteo: forecast values are invalid") from exc
        return self.out({"temp_c": temp, "temp_f": temp * 9 / 5 + 32, "wind": wind, "precip": precip})


# sd del margen final (pts/goles/carreras) por deporte: NBA ~11.5 (spread vs resultado), NFL ~13.5 (clásico), MLB ~4.0 y NHL ~3.0 (carreras/goles), soccer 1.6
# sd fútbol: dispersión real del margen en hándicap asiático ~1.5-1.8
SD_BY_SPORT = {"soccer": 1.6, "nba": 11.5, "nfl": 13.5, "mlb": 4.0, "nhl": 3.0}
_ALIAS = {"soc": "soccer", "football": "soccer"}


def get_sd(sport):
    k = str(sport or "").lower()
    return SD_BY_SPORT.get(_ALIAS.get(k, k), 3.0)
