"""Sport-neutral envelope for walk-forward reports without mixing metrics."""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from .nba_walkforward import NBAWalkForwardReport
from .soccer_walkforward import SoccerWalkForwardReport


@dataclass(frozen=True)
class WalkForwardMetric:
    name: str
    value: float | None
    unit: str
    optimization: str = "lower"


@dataclass(frozen=True)
class WalkForwardSummary:
    """Common metadata envelope; metric definitions remain sport-specific."""

    sport: str
    engine_version: str
    start: dt.datetime
    end: dt.datetime
    evaluated: int
    skipped: int
    scope: str
    metrics: tuple[WalkForwardMetric, ...]

    @property
    def total_candidates(self) -> int:
        return self.evaluated + self.skipped


def _validate_counts(evaluated: int, skipped: int) -> None:
    for name, value in (("evaluated", evaluated), ("skipped", skipped)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")


def _metric(name: str, value: float | None, unit: str) -> WalkForwardMetric:
    if value is not None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{name} must be finite or None")
        if value < 0:
            raise ValueError(f"{name} cannot be negative")
    return WalkForwardMetric(name=name, value=value, unit=unit)


def summarize_soccer_report(report: SoccerWalkForwardReport) -> WalkForwardSummary:
    if not isinstance(report, SoccerWalkForwardReport):
        raise TypeError("report must be a SoccerWalkForwardReport")
    _validate_counts(report.evaluated, report.skipped)
    return WalkForwardSummary(
        sport="SOC",
        engine_version=report.engine_version,
        start=report.start,
        end=report.end,
        evaluated=report.evaluated,
        skipped=report.skipped,
        scope=report.league,
        metrics=(
            _metric("brier_score", report.mean_brier, "multiclass_probability_score"),
            _metric("log_loss", report.mean_log_loss, "nats_per_fixture"),
        ),
    )


def summarize_nba_report(report: NBAWalkForwardReport) -> WalkForwardSummary:
    if not isinstance(report, NBAWalkForwardReport):
        raise TypeError("report must be an NBAWalkForwardReport")
    _validate_counts(report.evaluated, report.skipped)
    return WalkForwardSummary(
        sport="NBA",
        engine_version=report.engine_version,
        start=report.start,
        end=report.end,
        evaluated=report.evaluated,
        skipped=report.skipped,
        scope=report.provider,
        metrics=(
            _metric("mean_absolute_error", report.mean_absolute_error, "points"),
            _metric("root_mean_squared_error", report.root_mean_squared_error, "points"),
        ),
    )
