import datetime as dt
import hashlib
import json
import os
import statistics as st
from collections import Counter

from ..config import settings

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

    def __init__(self, cache=None, client=None, timeout=12.0, key=None):
        self.cg, self.cs = cache if cache else _cache()
        self.client, self.timeout, self._key = client, timeout, key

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
        # No persistir claves/tokens de query string dentro de las claves de Redis/PostgreSQL.
        payload = json.dumps({"path": path, "params": params or {}}, sort_keys=True, default=str, separators=(",", ":"))
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        ck = f"http:{self.name}:{digest}"
        hit = self.cg(ck)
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
        self.cs(ck, j, TTL[kind])
        return j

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
            return None
        j = await self.get(path, params, kind)
        return self.out(j.get("response")) if isinstance(j, dict) else None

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
            return None
        j = await self.get("/sports", {"apiKey": self.key()}, "sports")
        return self.out(j) if isinstance(j, list) else None

    async def spreads(self, sport_key, regions="us"):
        if not self.key():
            return None
        j = await self.get(f"/sports/{sport_key}/odds", {"apiKey": self.key(), "regions": regions, "markets": "spreads", "oddsFormat": "decimal"}, "odds")
        if not isinstance(j, list):
            return None
        ev = []
        for e in j:
            rows = []
            market_updates = []
            for b in e.get("bookmakers", []):
                for mk in b.get("markets", []):
                    if mk.get("key") != "spreads":
                        continue
                    if mk.get("last_update"):
                        try:
                            market_updates.append(dt.datetime.fromisoformat(str(mk["last_update"]).replace("Z", "+00:00")))
                        except (TypeError, ValueError):
                            pass
                    o = {x["name"]: x for x in mk.get("outcomes", []) if x.get("name") in (e["home_team"], e["away_team"])}
                    h, a = o.get(e["home_team"]), o.get(e["away_team"])
                    if h and a and h.get("point") is not None and h.get("price") and a.get("price"):
                        rows.append((h["point"], h["price"], a["price"]))
            if rows:
                pt = Counter(r[0] for r in rows).most_common(1)[0][0]
                same = [r for r in rows if r[0] == pt]
                ev.append({"home": e["home_team"], "away": e["away_team"], "commence": e.get("commence_time"), "line": -pt,
                           "price_home": st.median(r[1] for r in same), "price_away": st.median(r[2] for r in same), "books": len(same),
                           "fetched_at": min(market_updates) if market_updates else None})
        return self.out(ev)


class OpenMeteoClient(Base):
    name, base = "open_meteo", "https://api.open-meteo.com/v1"

    async def geocode(self, city):
        j = await self.get("/search", {"name": city, "count": 1, "language": "en"}, "geo", url="https://geocoding-api.open-meteo.com/v1/search")
        r = (j or {}).get("results") or []
        return self.out({"lat": r[0]["latitude"], "lon": r[0]["longitude"]}) if r else None

    async def at(self, lat, lon, when):
        d = when.astimezone(dt.timezone.utc)
        j = await self.get("/forecast", {"latitude": round(lat, 3), "longitude": round(lon, 3), "hourly": "temperature_2m,wind_speed_10m,precipitation",
                                         "start_date": d.strftime("%Y-%m-%d"), "end_date": d.strftime("%Y-%m-%d"), "timezone": "UTC"}, "weather")
        try:
            h = j["hourly"]
            i = d.hour
            c = h["temperature_2m"][i]
            return self.out({"temp_c": c, "temp_f": c * 9 / 5 + 32, "wind": h["wind_speed_10m"][i], "precip": h["precipitation"][i]}) if c is not None else None
        except (TypeError, KeyError, IndexError):
            return None


# sd del margen final (pts/goles/carreras) por deporte: NBA ~11.5 (spread vs resultado), NFL ~13.5 (clásico), MLB ~4.0 y NHL ~3.0 (carreras/goles), soccer 1.6
# sd fútbol: dispersión real del margen en hándicap asiático ~1.5-1.8
SD_BY_SPORT = {"soccer": 1.6, "nba": 11.5, "nfl": 13.5, "mlb": 4.0, "nhl": 3.0}
_ALIAS = {"soc": "soccer", "football": "soccer"}


def get_sd(sport):
    k = str(sport or "").lower()
    return SD_BY_SPORT.get(_ALIAS.get(k, k), 3.0)
