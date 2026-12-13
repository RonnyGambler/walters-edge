"""OpenWeatherMap — clima de respaldo. GET /data/2.5/forecast (3 h de resolución, units=imperial -> °F y mph)."""
from __future__ import annotations

import datetime as dt

from ...config import settings
from ...ingest.base import HttpClient, SourceError
from ..base import BaseProvider


class OpenWeatherMap(BaseProvider):
    name = "openweather"
    category = "weather"
    env_key = "openweather_key"

    def __init__(self):
        self.http = HttpClient("https://api.openweathermap.org/data/2.5", min_interval=1.0)

    def fetch(self, lat: float, lon: float, when, **_):
        return self.http.get("forecast", {"lat": lat, "lon": lon, "units": "imperial", "appid": settings.openweather_key})

    def normalize(self, raw, when=None, **_):
        target = when.astimezone(dt.timezone.utc).timestamp()
        items = raw.get("list") or []
        if not items:
            raise SourceError("OpenWeatherMap sin pronóstico")
        it = min(items, key=lambda x: abs(x["dt"] - target))
        if abs(it["dt"] - target) > 5 * 3600:
            raise SourceError("pronóstico fuera de rango")
        rain = (it.get("rain") or {}).get("3h", 0.0)
        return {"temp_f": it["main"]["temp"], "wind_mph": it["wind"]["speed"], "precip_mm": rain}

    def health_check(self) -> bool:
        return bool(self.http.get("weather", {"lat": 51.5, "lon": -0.12, "appid": settings.openweather_key}))
