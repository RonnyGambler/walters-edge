"""Interfaz común de proveedores. Cada proveedor implementa fetch() -> normalize(); health_check() dice si responde.

`fetch` hace la petición HTTP y devuelve la respuesta cruda; `normalize` la convierte a la estructura común
(para cuotas: `NormalizedMatch`). Así el WaltersEngine nunca ve el formato de un proveedor concreto.
"""
from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from ..config import settings


@dataclass(frozen=True)
class OddsObservation:
    """One immutable provider/bookmaker/market/outcome quote observation."""
    provider: str
    provider_event_id: str
    bookmaker_key: Optional[str]
    bookmaker_title: Optional[str]
    market_key: str
    period: str
    outcome_key: str
    outcome_name: str
    line: Optional[float]
    odds_decimal: float
    observed_at: dt.datetime
    received_at: dt.datetime
    raw_payload_hash: str
    normalizer_version: str


@dataclass
class NormalizedMatch:
    """Partido + cuotas, igual para cualquier proveedor de cuotas.

    markets: {"spread": {line, price_home, price_away, best_home, best_away, n_books},
              "h2h": {price_home, price_away, price_draw, n_books},
              "totals": {line, price_home (over), price_away (under), n_books}}   (cuotas decimales)
    """
    ext_id: str
    league: str
    home: str
    away: str
    kickoff: dt.datetime
    markets: dict = field(default_factory=dict)
    source: str = ""
    fetched_at: Optional[dt.datetime] = None
    observations: list[OddsObservation] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class BaseProvider(ABC):
    name: str = "base"
    category: str = ""             # odds | stats | injuries | weather | news
    sports: tuple = ()             # vacío = todos
    env_key: str = ""              # nombre del atributo en settings con la clave ("" = no requiere)

    @property
    def rps(self) -> float:
        return float(getattr(settings, f"{self.name}_rps", 1.0) or 1.0)

    def configured(self) -> bool:
        return not self.env_key or bool(getattr(settings, self.env_key, ""))

    @abstractmethod
    def fetch(self, **params) -> Any:
        """Petición cruda. Debe lanzar SourceError ante timeout / 429 / 5xx / clave ausente."""

    @abstractmethod
    def normalize(self, raw: Any, **params) -> Any:
        """Respuesta cruda -> estructura común."""

    @abstractmethod
    def health_check(self) -> bool:
        """True si el proveedor responde (usar endpoints que no gasten cuota cuando existan)."""

    def get(self, **params) -> Any:
        return self.normalize(self.fetch(**params), **params)
