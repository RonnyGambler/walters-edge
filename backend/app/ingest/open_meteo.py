"""Open-Meteo (gratis, sin clave): geocodificación y pronóstico por hora. https://open-meteo.com/en/docs"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from .base import HttpClient, SourceError, require_source_eligibility


class OpenMeteo:
    name = "open_meteo"

    def __init__(self, source_gate=None):
        self.source_gate = source_gate
        self.geo = HttpClient("https://geocoding-api.open-meteo.com/v1", min_interval=0.3)
        self.fc = HttpClient("https://api.open-meteo.com/v1", min_interval=0.3)

    def geocode(self, city: str) -> Optional[dict]:
        params = {"name": city, "count": 1, "language": "en"}
        require_source_eligibility(
            self.source_gate, provider=self, category="weather",
            endpoint="/search", params=params,
        )
        r = self.geo.get("search", params)
        res = (r.get("results") or [None])[0]
        return {"lat": res["latitude"], "lon": res["longitude"]} if res else None

    def forecast(self, lat: float, lon: float, when: dt.datetime) -> dict:
        """Temperatura (°F), viento (mph) y precipitación (mm) a la hora del partido, y el huso del lugar (horas)."""
        params = {
            "latitude": lat, "longitude": lon, "hourly": "temperature_2m,wind_speed_10m,precipitation",
            "temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "timezone": "UTC", "forecast_days": 8,
        }
        require_source_eligibility(
            self.source_gate, provider=self, category="weather",
            endpoint="/forecast", params=params,
        )
        r = self.fc.get("forecast", params)
        try:
            hh = r["hourly"]
            when_utc = when.astimezone(dt.timezone.utc).replace(minute=0, second=0, microsecond=0, tzinfo=None)
            i = hh["time"].index(when_utc.strftime("%Y-%m-%dT%H:00"))
            return {"temp_f": hh["temperature_2m"][i], "wind_mph": hh["wind_speed_10m"][i], "precip_mm": hh["precipitation"][i]}
        except (KeyError, ValueError, IndexError) as e:
            raise SourceError(f"pronóstico no disponible para esa hora: {e}")

    def utc_offset_hours(self, lat: float, lon: float) -> Optional[float]:
        """Huso horario actual del lugar (incluye horario de verano)."""
        params = {"latitude": lat, "longitude": lon, "current": "temperature_2m", "timezone": "auto", "forecast_days": 1}
        require_source_eligibility(
            self.source_gate, provider=self, category="weather",
            endpoint="/forecast", params=params,
        )
        r = self.fc.get("forecast", params)
        s = r.get("utc_offset_seconds")
        return s / 3600 if s is not None else None
