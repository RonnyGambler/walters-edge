"""Pure, offline temporal projection of verified player injury evidence.

This module is deliberately disconnected from WaltersCore, Data.players(),
the provider registry, schedulers, shadow collection and live predictions.
It never infers that a player is healthy from missing observations.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping

_ALLOWED_COVERAGE = frozenset({"complete", "partial", "empty_unknown", "not_covered", "provider_error"})
_ALLOWED_STATUS = frozenset({"out", "questionable", "doubtful", "probable", "unknown"})


def _positive_id(value, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _timestamp(value, label: str) -> dt.datetime:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{label} must be an ISO datetime") from exc
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value.astimezone(dt.timezone.utc)


def project_injury_context_for_fixture(
    fixture: Mapping,
    reports: list,
    *,
    feature_cutoff: dt.datetime,
) -> dict:
    """Project captured reports for one fixture without I/O or name matching.

    Each observation carries explicit verified canonical player/team mappings.
    The provider fixture ID must exactly match the fixture's explicit
    provider_fixture_ids mapping. No fuzzy identity resolution is attempted.

    Complete describes the provider query scope, not medical completeness for
    every player. Missing observations therefore remain unknown, never healthy.
    """
    if not isinstance(fixture, Mapping):
        raise ValueError("fixture must be an object")
    sport = fixture.get("sport")
    if not isinstance(sport, str) or not sport.strip():
        raise ValueError("fixture sport is required")
    sport = sport.strip().upper()
    match_id = _positive_id(fixture.get("match_id"), "match_id")
    home_id = _positive_id(fixture.get("home_team_id"), "home_team_id")
    away_id = _positive_id(fixture.get("away_team_id"), "away_team_id")
    if home_id == away_id:
        raise ValueError("fixture teams must be distinct")
    kickoff = _timestamp(fixture.get("kickoff_at"), "kickoff_at")
    cutoff = _timestamp(feature_cutoff, "feature_cutoff")
    if cutoff >= kickoff:
        raise ValueError("feature_cutoff must be strictly before kickoff")

    provider_fixtures = fixture.get("provider_fixture_ids")
    if not isinstance(provider_fixtures, Mapping) or not provider_fixtures:
        raise ValueError("explicit provider_fixture_ids are required")
    normalized_fixtures = {}
    for provider, provider_fixture_id in provider_fixtures.items():
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider name must be non-empty")
        if isinstance(provider_fixture_id, bool) or not isinstance(provider_fixture_id, (str, int)):
            raise ValueError("provider fixture ID must be a string or integer")
        provider_fixture_id = str(provider_fixture_id).strip()
        if not provider_fixture_id:
            raise ValueError("provider fixture ID must be non-empty")
        normalized_fixtures[provider.strip()] = provider_fixture_id

    if not isinstance(reports, list):
        raise ValueError("reports must be a list")

    accepted = {}
    rejected = []
    observed_scopes = []
    for report in reports:
        if not isinstance(report, Mapping):
            raise ValueError("report must be an object")
        provider = report.get("provider")
        if not isinstance(provider, str) or provider not in normalized_fixtures:
            rejected.append("provider_unmapped")
            continue
        if report.get("sport") != sport:
            rejected.append("sport_mismatch")
            continue
        coverage = report.get("coverage_status")
        if coverage not in _ALLOWED_COVERAGE:
            raise ValueError("report has unsupported coverage_status")
        observed_at = _timestamp(report.get("observed_at"), "observed_at")
        if observed_at >= cutoff:
            rejected.append("report_observed_at_or_after_cutoff")
            continue
        observed_scopes.append(coverage)
        observations = report.get("observations")
        if not isinstance(observations, list):
            raise ValueError("report observations must be a list")
        if coverage not in ("complete", "partial"):
            if observations:
                raise ValueError("non-data coverage report cannot contain observations")
            continue

        for observation in observations:
            if not isinstance(observation, Mapping):
                raise ValueError("observation must be an object")
            provider_fixture_id = observation.get("provider_fixture_id")
            if provider_fixture_id is None or str(provider_fixture_id) != normalized_fixtures[provider]:
                rejected.append("fixture_unmapped")
                continue
            if observation.get("identity_status") != "verified":
                rejected.append("identity_unverified")
                continue
            try:
                canonical_player_id = _positive_id(observation.get("canonical_player_id"), "canonical_player_id")
                canonical_team_id = _positive_id(observation.get("canonical_team_id"), "canonical_team_id")
            except ValueError:
                rejected.append("identity_unverified")
                continue
            if canonical_team_id not in (home_id, away_id):
                rejected.append("team_mismatch")
                continue
            status_value = observation.get("status_normalized")
            if status_value not in _ALLOWED_STATUS:
                raise ValueError("observation has unsupported normalized status")
            published_at = observation.get("provider_published_at")
            if published_at is not None and _timestamp(published_at, "provider_published_at") >= cutoff:
                rejected.append("published_at_or_after_cutoff")
                continue

            key = (canonical_player_id, canonical_team_id)
            evidence = {
                "canonical_player_id": canonical_player_id,
                "canonical_team_id": canonical_team_id,
                "match_id": match_id,
                "status": status_value,
                "provider": provider,
                "fetch_id": report.get("fetch_id"),
                "observed_at": observed_at.isoformat(),
                "provider_published_at": (
                    _timestamp(published_at, "provider_published_at").isoformat()
                    if published_at is not None else None
                ),
            }
            previous = accepted.get(key)
            if previous is None:
                accepted[key] = evidence
            elif previous.get("status") == "conflict":
                previous["evidence"].append(evidence)
            elif previous["status"] != status_value:
                accepted[key] = {"identity": key, "status": "conflict", "evidence": [previous, evidence]}
            elif observed_at > _timestamp(previous["observed_at"], "previous observed_at"):
                accepted[key] = evidence

    projected = list(accepted.values())
    conflicts = sum(row.get("status") == "conflict" for row in projected)
    projected.sort(key=lambda row: (
        row.get("canonical_team_id", row.get("identity", (0, 0))[1]),
        row.get("canonical_player_id", row.get("identity", (0, 0))[0]),
    ))
    if conflicts:
        result_status = "conflict"
    elif projected:
        result_status = "provisional" if "partial" in observed_scopes or rejected else "available"
    else:
        result_status = "unknown"
    return {
        "contract": "player_injury_context.v1",
        "sport": sport,
        "match_id": match_id,
        "kickoff_at": kickoff.isoformat(),
        "feature_cutoff": cutoff.isoformat(),
        "status": result_status,
        "coverage_scopes": sorted(observed_scopes),
        "rejection_reasons": sorted(set(rejected)),
        "observations": projected,
        "missing_means_healthy": False,
    }
