"""Registro por defecto. Orden = prioridad (primario primero)."""
from app.engine.provider_source_catalog import ProviderSourceCatalog
from app.engine.provider_source_policy import (
    DEFAULT_PROVIDER_SOURCE_CATALOG,
    build_provider_source_gate,
)

from .base import BaseProvider, NormalizedMatch  # noqa: F401
from .injuries.api_football_injuries import ApiFootballInjuryProvider
from .injuries.file_injuries import FileInjuryProvider
from .injuries.rotowire import RotoWire
from .injuries.sportsdataio_injuries import SportsDataIOInjuries
from .news.newsapi import NewsApiProvider
from .odds.odds_api_io import OddsApiIo
from .odds.the_odds_api import TheOddsApi
from .registry import ProviderRegistry
from .stats.api_football import ApiFootballStats
from .stats.nhl_api import NhlApi
from .stats.openfoot import OpenFootStats
from .stats.sportsdataio import SportsDataIOStats
from .weather.open_meteo import OpenMeteoProvider
from .weather.openweathermap import OpenWeatherMap


def build_registry(
    *,
    catalog: ProviderSourceCatalog = DEFAULT_PROVIDER_SOURCE_CATALOG,
    **kw,
) -> ProviderRegistry:
    # Bind every default runtime registry to one immutable central catalog
    # snapshot. An explicitly supplied gate remains an explicit override.
    if "source_gate" not in kw:
        kw["source_gate"] = build_provider_source_gate(catalog)
    r = ProviderRegistry(**kw)
    for p in (TheOddsApi(), OddsApiIo(), ApiFootballStats(), OpenFootStats(), SportsDataIOStats(), NhlApi(),
              RotoWire(), SportsDataIOInjuries(), ApiFootballInjuryProvider(), FileInjuryProvider(),
              OpenMeteoProvider(), OpenWeatherMap(), NewsApiProvider()):
        r.register(p)
    return r


registry = build_registry()
