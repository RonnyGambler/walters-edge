"""Explicit registry for the independent SOC and NBA shadow engines.

This registry is intentionally offline: it performs no provider I/O, persistence,
calibration activation, or stake decisions. It prevents accidental cross-sport
routing while the live pipeline is still being separated.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .nba_model import MODEL_VERSION as NBA_MODEL_VERSION, project_game
from .soccer_score_model import MODEL_VERSION as SOC_MODEL_VERSION, predict_scoreline
from .soccer_xg import MODEL_VERSION as SOC_XG_MODEL_VERSION, SoccerXGEngine, SoccerXGRatings


@dataclass(frozen=True)
class ShadowEngineResult:
    sport: str
    engine_version: str
    projection: Any


class NBAEfficiencyShadowEngine:
    sport = "NBA"
    version = NBA_MODEL_VERSION

    def project(self, **inputs: float) -> ShadowEngineResult:
        result = project_game(**inputs)
        return ShadowEngineResult(self.sport, self.version, result)


class SoccerXGShadowEngine:
    sport = "SOC"
    version = f"{SOC_XG_MODEL_VERSION}+{SOC_MODEL_VERSION}"

    def __init__(self, xg_engine: SoccerXGEngine | None = None) -> None:
        self.xg_engine = xg_engine or SoccerXGEngine()

    def project(self, *, ratings: SoccerXGRatings, home_id: int, away_id: int,
                home_multiplier: float = 1.08, max_goals: int = 10) -> ShadowEngineResult:
        home_xg, away_xg = self.xg_engine.expected_goals(
            ratings, home_id, away_id, home_multiplier=home_multiplier
        )
        result = predict_scoreline(home_xg, away_xg, max_goals=max_goals)
        return ShadowEngineResult(self.sport, self.version, result)


_ENGINES = {
    "NBA": NBAEfficiencyShadowEngine,
    "SOC": SoccerXGShadowEngine,
}


def get_shadow_engine(sport: str):
    """Return a fresh sport-specific engine; unknown sports fail closed."""
    if not isinstance(sport, str):
        raise ValueError("sport must be NBA or SOC")
    key = sport.strip().upper()
    engine_type = _ENGINES.get(key)
    if engine_type is None:
        raise ValueError(f"no independent shadow engine registered for {key!r}")
    return engine_type()
