"""Open-Meteo — clima primario (sin clave). Temperatura °F, viento mph, precipitación mm a la hora del partido."""
from __future__ import annotations

from ...ingest.open_meteo import OpenMeteo
from ..base import BaseProvider


class OpenMeteoProvider(BaseProvider):
    name = "open_meteo"
    category = "weather"

    def __init__(self):
        self.api = OpenMeteo()

    def fetch(self, lat: float, lon: float, when, **_):
        self.api.source_gate = getattr(self, "source_gate", None)
        return self.api.forecast(lat, lon, when)

    def normalize(self, raw, **_):
        return {"temp_f": raw["temp_f"], "wind_mph": raw["wind_mph"], "precip_mm": raw["precip_mm"]}

    def health_check(self) -> bool:
        return False

    def _legacy_fetch(self, lat: float, lon: float, when, **_):

    def fetch(self, lat: float, lon: float, when, **_):
        return self.api.forecast(lat, lon, when)
