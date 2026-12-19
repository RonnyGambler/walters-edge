#!/usr/bin/env python3
"""Smoke test de fuentes reales (sin BD): API-Football, The Odds API, Open-Meteo."""
import asyncio
import datetime as dt
import os
import sys

import importlib
import types

_B = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "app")
for _n, _s in (("app", ""), ("app.providers", "providers")):      # carga aislada: no exige pydantic/SQLAlchemy
    _m = types.ModuleType(_n)
    _m.__path__ = [os.path.join(_B, _s) if _s else _B]
    sys.modules[_n] = _m
sys.path.insert(0, os.path.join(_B, ".."))
from app.providers.http_clients import ApiFootballClient, OpenMeteoClient, TheOddsApiClient, env  # noqa: E402


async def main():
    day = dt.date.today().isoformat()
    if not env("APIFOOTBALL_KEY", "API_FOOTBALL_KEY"):
        print("SKIP: APIFOOTBALL_KEY ausente")
    else:
        r = await ApiFootballClient().fixtures(day, league=39)
        d = (r or {}).get("data") or []
        if d:
            f = d[0]
            print("API-Football OK:", f["teams"]["home"]["name"], "vs", f["teams"]["away"]["name"], f["fixture"]["date"])
        else:
            print("API-Football:", "sin partidos hoy en Premier" if r else "FALLO/sin respuesta")
    if not env("ODDS_API_KEY"):
        print("SKIP: ODDS_API_KEY ausente")
    else:
        r = await TheOddsApiClient().spreads("soccer_epl", "eu")
        d = (r or {}).get("data") or []
        if d:
            e = d[0]
            print("Odds OK:", e["home"], "vs", e["away"], "línea", e["line"], "cuotas", e["price_home"], e["price_away"])
        else:
            print("Odds:", "sin eventos con spread" if r else "FALLO/sin respuesta")
    r = await OpenMeteoClient().at(51.5072, -0.1276, dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3))
    t = (r or {}).get("data")
    print("Open-Meteo OK: Londres %.1f°C" % t["temp_c"] if t else "Open-Meteo: FALLO/sin respuesta")


if __name__ == "__main__":
    asyncio.run(main())
