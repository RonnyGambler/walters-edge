"""Canonicalize player observations against bitemporal player/team/fixture identity.

Pure/offline contract only. It does not load crosswalks, call providers, write
storage, infer names, or feed a prediction engine.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping

from .player_identity import resolve_player_identity
from .team_identity import resolve_player_team_affiliation, resolve_team_identity

_ALLOWED_OBSERVATION_TYPES = frozenset({"injury", "lineup", "player_stats"})
_ALLOWED_COVERAGE = frozenset({"complete", "partial"})
_ALLOWED_INJURY_STATUS = frozenset({"out", "questionable", "doubtful", "probable", "unknown"})


def _normalize_facts(observation: Mapping, observation_type: str) -> dict:
    """Keep only typed, normalized player facts; never persist raw provider blobs."""
    facts = {}
    if observation_type == "injury":
        status = observation.get("status_normalized")
        if status not in _ALLOWED_INJURY_STATUS:
            raise ValueError("injury observation requires supported status_normalized")
        facts["status_normalized"] = status
    if observation_type == "lineup":
        starter = observation.get("is_starter")
        if starter is not None and not isinstance(starter, bool):
            raise ValueError("lineup is_starter must be boolean or null")
        facts["is_starter"] = starter
    if observation_type in {"lineup", "player_stats"}:
        minutes = observation.get("minutes_played")
        if minutes is not None and (
            not isinstance(minutes, int) or isinstance(minutes, bool) or minutes < 0
        ):
            raise ValueError("minutes_played must be a non-negative integer or null")
        facts["minutes_played"] = minutes
    return facts


def _timestamp(value, label: str) -> dt.datetime:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{label} must be an ISO datetime") from exc
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value.astimezone(dt.timezone.utc)


def _provider_id(value, label: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{label} must be a string or integer")
    result = str(value).strip()
    if not result or len(result) > 80:
        raise ValueError(f"{label} must be non-empty and at most 80 characters")
    return result


def project_canonical_player_observations(
    fixture: Mapping,
    observations: list,
    *,
    player_crosswalk_rows: list,
    team_crosswalk_rows: list,
    affiliation_rows: list,
    feature_cutoff: dt.datetime,
) -> dict:
    """Resolve exact identities and project player observations for one fixture.

    The fixture supplies canonical home/away team IDs, provider fixture IDs,
    and kickoff. Each observation supplies provider/sport-scoped player/team/
    fixture IDs, observed_at, optional provider_published_at, observation_type
    and coverage_status. Identity and affiliation are evaluated at kickoff,
    using only crosswalk/affiliation rows recorded strictly before cutoff.
    """
    if not isinstance(fixture, Mapping):
        raise ValueError("fixture must be an object")
    sport = fixture.get("sport")
    if not isinstance(sport, str) or not sport.strip():
        raise ValueError("fixture sport is required")
    sport = sport.strip().upper()
    match_id = fixture.get("match_id")
    if not isinstance(match_id, int) or isinstance(match_id, bool) or match_id <= 0:
        raise ValueError("match_id must be a positive integer")
    home_id = fixture.get("home_team_id")
    away_id = fixture.get("away_team_id")
    for value, label in ((home_id, "home_team_id"), (away_id, "away_team_id")):
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{label} must be a positive integer")
    if home_id == away_id:
        raise ValueError("fixture teams must be distinct")
    kickoff = _timestamp(fixture.get("kickoff_at"), "kickoff_at")
    cutoff = _timestamp(feature_cutoff, "feature_cutoff")
    if cutoff >= kickoff:
        raise ValueError("feature_cutoff must be strictly before kickoff")
    provider_fixture_ids = fixture.get("provider_fixture_ids")
    if not isinstance(provider_fixture_ids, Mapping) or not provider_fixture_ids:
        raise ValueError("explicit provider_fixture_ids are required")
    normalized_fixture_ids = {
        provider: _provider_id(source_id, "provider_fixture_id")
        for provider, source_id in provider_fixture_ids.items()
        if isinstance(provider, str) and provider.strip()
    }
    if len(normalized_fixture_ids) != len(provider_fixture_ids):
        raise ValueError("provider names must be non-empty strings")
    if not isinstance(observations, list):
        raise ValueError("observations must be a list")
    for rows, label in (
        (player_crosswalk_rows, "player_crosswalk_rows"),
        (team_crosswalk_rows, "team_crosswalk_rows"),
        (affiliation_rows, "affiliation_rows"),
    ):
        if not isinstance(rows, list):
            raise ValueError(f"{label} must be a list")

    accepted = {}
    rejected = []
    coverage_scopes = []
    for observation in observations:
        if not isinstance(observation, Mapping):
            raise ValueError("observation must be an object")
        provider = observation.get("provider")
        if not isinstance(provider, str) or provider not in normalized_fixture_ids:
            rejected.append("provider_unmapped")
            continue
        if observation.get("sport") != sport:
            rejected.append("sport_mismatch")
            continue
        fixture_id = _provider_id(observation.get("provider_fixture_id"), "provider_fixture_id")
        if fixture_id != normalized_fixture_ids[provider]:
            rejected.append("fixture_unmapped")
            continue
        observed_at = _timestamp(observation.get("observed_at"), "observed_at")
        if observed_at >= cutoff:
            rejected.append("observed_at_or_after_cutoff")
            continue
        published_at = observation.get("provider_published_at")
        if published_at is not None and _timestamp(published_at, "provider_published_at") >= cutoff:
            rejected.append("published_at_or_after_cutoff")
            continue
        observation_type = observation.get("observation_type")
        if observation_type not in _ALLOWED_OBSERVATION_TYPES:
            raise ValueError("unsupported observation_type")
        coverage = observation.get("coverage_status")
        if coverage not in _ALLOWED_COVERAGE:
            raise ValueError("unsupported coverage_status")
        coverage_scopes.append(coverage)

        player_result = resolve_player_identity(
            player_crosswalk_rows,
            provider=provider,
            sport=sport,
            provider_player_id=observation.get("provider_player_id"),
            identity_valid_at=kickoff,
            known_at=cutoff,
        )
        team_result = resolve_team_identity(
            team_crosswalk_rows,
            provider=provider,
            sport=sport,
            provider_team_id=observation.get("provider_team_id"),
            identity_valid_at=kickoff,
            known_at=cutoff,
        )
        if player_result["status"] != "verified":
            rejected.append("player_identity_" + player_result["status"])
            continue
        if team_result["status"] != "verified":
            rejected.append("team_identity_" + team_result["status"])
            continue
        affiliation = resolve_player_team_affiliation(
            affiliation_rows,
            canonical_player_id=player_result["canonical_player_id"],
            sport=sport,
            identity_valid_at=kickoff,
            known_at=cutoff,
        )
        if affiliation["status"] != "verified":
            rejected.append("player_affiliation_" + affiliation["status"])
            continue
        canonical_team_id = team_result["canonical_team_id"]
        if canonical_team_id not in (home_id, away_id):
            rejected.append("team_not_in_fixture")
            continue
        if affiliation["canonical_team_id"] != canonical_team_id:
            rejected.append("affiliation_team_mismatch")
            continue

        canonical_player_id = player_result["canonical_player_id"]
        key = (canonical_player_id, observation_type)
        record = {
            "canonical_player_id": canonical_player_id,
            "canonical_team_id": canonical_team_id,
            "team_side": "home" if canonical_team_id == home_id else "away",
            "observation_type": observation_type,
            "provider": provider,
            "provider_fixture_id": fixture_id,
            "observed_at": observed_at.isoformat(),
            "provider_published_at": (
                _timestamp(published_at, "provider_published_at").isoformat()
                if published_at is not None else None
            ),
            "coverage_status": coverage,
            "source_record_id": observation.get("source_record_id"),
            "facts": _normalize_facts(observation, observation_type),
        }
        previous = accepted.get(key)
        if previous is None:
            accepted[key] = record
        elif previous.get("status") in {"conflict", "duplicate_cross_provider"}:
            previous["evidence"].append(record)
            if previous.get("status") != "conflict":
                evidence = previous["evidence"]
                facts_values = {
                    item["facts"].get("status_normalized")
                    if observation_type == "injury"
                    else item["facts"].get("is_starter")
                    for item in evidence
                    if (
                        observation_type == "injury"
                        or (
                            observation_type == "lineup"
                            and item["facts"].get("is_starter") is not None
                        )
                    )
                }
                team_values = {
                    item.get("canonical_team_id")
                    for item in evidence
                    if item.get("canonical_team_id") is not None
                }
                if len(team_values) > 1:
                    previous["status"] = "conflict"
                    previous["reason"] = "cross_provider_team_conflict"
                elif observation_type in {"injury", "lineup"} and len(facts_values) > 1:
                    previous["status"] = "conflict"
                    previous["reason"] = "cross_provider_fact_conflict"
        elif previous["canonical_team_id"] != canonical_team_id:
            accepted[key] = {
                "canonical_player_id": canonical_player_id,
                "observation_type": observation_type,
                "status": "conflict",
                "reason": "same_player_resolved_to_multiple_fixture_teams",
                "evidence": [previous, record],
            }
        elif previous["provider"] != provider:
            facts_conflict = (
                observation_type == "injury"
                and previous["facts"].get("status_normalized") != record["facts"].get("status_normalized")
            ) or (
                observation_type == "lineup"
                and previous["facts"].get("is_starter") is not None
                and record["facts"].get("is_starter") is not None
                and previous["facts"].get("is_starter") != record["facts"].get("is_starter")
            )
            accepted[key] = {
                "canonical_player_id": canonical_player_id,
                "observation_type": observation_type,
                "status": "conflict" if facts_conflict else "duplicate_cross_provider",
                "reason": "cross_provider_fact_conflict" if facts_conflict else "cross_provider_duplicate_requires_review",
                "evidence": [previous, record],
            }
        elif observed_at > _timestamp(previous["observed_at"], "previous observed_at"):
            accepted[key] = record

    projected = list(accepted.values())
    projected.sort(key=lambda item: (
        item["canonical_player_id"],
        item["observation_type"],
    ))
    conflicts = any(item.get("status") == "conflict" for item in projected)
    duplicate_cross_provider = any(item.get("status") == "duplicate_cross_provider" for item in projected)
    if conflicts:
        status = "conflict"
    elif duplicate_cross_provider:
        status = "provisional"
    elif projected:
        status = "provisional" if rejected or "partial" in coverage_scopes else "available"
    else:
        status = "unknown"

    return {
        "contract": "canonical_player_fixture_context.v1",
        "sport": sport,
        "match_id": match_id,
        "kickoff_at": kickoff.isoformat(),
        "feature_cutoff": cutoff.isoformat(),
        "status": status,
        "coverage_scopes": sorted(coverage_scopes),
        "rejection_reasons": sorted(set(rejected)),
        "observations": projected,
        "missing_means_healthy": False,
        "identity_policy": "exact_bitemporal_crosswalks_only",
    }
