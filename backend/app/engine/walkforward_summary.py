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
    normalizer_versions: tuple[str, ...] = ()
    invalid_targets: int = 0
    data_sources: tuple[str, ...] = ()
    availability_policy: str = ""
    invalid_targets: int = 0

    @property
    def total_candidates(self) -> int:
        return self.evaluated + self.skipped


def _validate_counts(evaluated: int, skipped: int) -> None:
    for name, value in (("evaluated", evaluated), ("skipped", skipped)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")


def _validate_report_metadata(report, scope: str) -> None:
    for name, value in (("start", report.start), ("end", report.end)):
        if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be a timezone-aware datetime")
    if report.start >= report.end:
        raise ValueError("report start must be earlier than end")
    if not isinstance(report.engine_version, str) or not report.engine_version.strip():
        raise ValueError("engine_version must be a non-empty string")
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("report scope must be a non-empty string")


def _validate_nba_provenance(report) -> tuple[str, ...]:
    versions = report.normalizer_versions
    if (not isinstance(versions, tuple)
            or any(not isinstance(value, str) or not value.strip() for value in versions)
            or versions != tuple(sorted(set(versions)))):
        raise ValueError("normalizer_versions must be a sorted tuple of unique non-empty strings")
    invalid = report.invalid_targets
    if isinstance(invalid, bool) or not isinstance(invalid, int) or invalid < 0 or invalid > report.skipped:
        raise ValueError("invalid_targets must be between zero and skipped")
    return versions


def _metric(name: str, value: float | None, unit: str, *, maximum: float | None = None) -> WalkForwardMetric:
    if value is not None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{name} must be finite or None")
        if value < 0:
            raise ValueError(f"{name} cannot be negative")
        if maximum is not None and value > maximum:
            raise ValueError(f"{name} cannot exceed {maximum}")
    return WalkForwardMetric(name=name, value=value, unit=unit)


def _validate_soccer_provenance(report) -> tuple[str, ...]:
    sources = report.data_sources
    if (not isinstance(sources, tuple)
            or any(not isinstance(value, str) or not value.strip() for value in sources)
            or sources != tuple(sorted(set(sources)))):
        raise ValueError("data_sources must be a sorted tuple of unique non-empty strings")
    policy = report.availability_policy
    if policy != "final_match_and_both_team_stats_date_and_updated_at_before_target_kickoff":
        raise ValueError("unsupported SOC availability policy")
    if sources != ("api_football",):
        raise ValueError("SOC evaluator requires the verified API-Football source")
    invalid = report.invalid_targets
    if isinstance(invalid, bool) or not isinstance(invalid, int) or invalid < 0 or invalid > report.skipped:
        raise ValueError("invalid_targets must be between zero and skipped")
    return sources


def summarize_soccer_report(report: SoccerWalkForwardReport) -> WalkForwardSummary:
    if not isinstance(report, SoccerWalkForwardReport):
        raise TypeError("report must be a SoccerWalkForwardReport")
    _validate_counts(report.evaluated, report.skipped)
    _validate_report_metadata(report, report.league)
    sources = _validate_soccer_provenance(report)
    return WalkForwardSummary(
        sport="SOC",
        engine_version=report.engine_version,
        start=report.start,
        end=report.end,
        evaluated=report.evaluated,
        skipped=report.skipped,
        scope=report.league,
        data_sources=sources,
        availability_policy=report.availability_policy,
        invalid_targets=report.invalid_targets,
        metrics=(
            _metric("brier_score", report.mean_brier, "multiclass_probability_score", maximum=2.0),
            _metric("log_loss", report.mean_log_loss, "nats_per_fixture"),
        ),
    )


def summarize_nba_report(report: NBAWalkForwardReport) -> WalkForwardSummary:
    if not isinstance(report, NBAWalkForwardReport):
        raise TypeError("report must be an NBAWalkForwardReport")
    _validate_counts(report.evaluated, report.skipped)
    _validate_report_metadata(report, report.provider)
    versions = _validate_nba_provenance(report)
    return WalkForwardSummary(
        sport="NBA",
        engine_version=report.engine_version,
        start=report.start,
        end=report.end,
        evaluated=report.evaluated,
        skipped=report.skipped,
        scope=report.provider,
        normalizer_versions=versions,
        invalid_targets=report.invalid_targets,
        metrics=(
            _metric("mean_absolute_error", report.mean_absolute_error, "points"),
            _metric("root_mean_squared_error", report.root_mean_squared_error, "points"),
        ),
    )
