"""Conservative, offline evidence builders for SOC analysis envelopes.

These helpers do not query storage or providers. Callers must supply rows read
from the same database snapshot as the ShadowPrediction. Missing evidence stays
unknown; fixture counts alone never establish complete coverage.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _get(value: Any, key: str, default: Any = None) -> Any:
    return value.get(key, default) if isinstance(value, Mapping) else getattr(value, key, default)


def _utc(value: Any) -> dt.datetime | None:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, dt.datetime):
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def build_soccer_identity_evidence(
    match: Any,
    *,
    home_team: Any,
    away_team: Any,
    fixture_match_ids: Sequence[int] | None,
) -> dict[str, Any]:
    """Verify the local Match/provider crosswalk using explicit DB-read evidence.

    fixture_match_ids must contain every local Match.id with this API-Football
    fixture_id, not merely the current row. A reader should query this before
    calling the helper. No team-name or date-based matching is attempted.
    """
    match_id = _get(match, "id")
    sport = _get(match, "sport")
    fixture_id = _get(match, "fixture_id")
    ext_id = _get(match, "ext_id")
    league = _get(match, "league")
    home_id = _get(match, "home_id")
    away_id = _get(match, "away_id")

    base = {
        "canonical_match_id": match_id,
        "provider_ids": [],
        "identity_status": "unresolved",
        "kickoff_at": _get(match, "kickoff"),
    }
    if sport != "SOC" or not _positive_int(match_id):
        base["identity_status"] = "conflict"
        return base
    if not _positive_int(fixture_id) or not isinstance(ext_id, str) or not league:
        return base
    if ext_id != f"af-{fixture_id}":
        base["identity_status"] = "conflict"
        return base
    if (not _positive_int(home_id) or not _positive_int(away_id)
            or home_id == away_id):
        base["identity_status"] = "conflict"
        return base

    home_provider_id = _get(home_team, "api_id")
    away_provider_id = _get(away_team, "api_id")
    if (_get(home_team, "id") != home_id or _get(away_team, "id") != away_id
            or _get(home_team, "sport") != "SOC" or _get(away_team, "sport") != "SOC"
            or not _positive_int(home_provider_id) or not _positive_int(away_provider_id)
            or home_provider_id == away_provider_id):
        return base

    if not isinstance(fixture_match_ids, (list, tuple)):
        return base
    if any(not _positive_int(value) for value in fixture_match_ids):
        base["identity_status"] = "conflict"
        return base
    if list(fixture_match_ids) != [match_id]:
        base["identity_status"] = "conflict" if match_id in fixture_match_ids else "unresolved"
        return base

    base["provider_ids"] = [
        {"provider": "api_football", "entity": "fixture", "id": str(fixture_id)},
        {"provider": "api_football", "entity": "home_team", "id": str(home_provider_id)},
        {"provider": "api_football", "entity": "away_team", "id": str(away_provider_id)},
    ]
    base["identity_status"] = "verified"
    return base


def build_soccer_coverage_evidence(
    shadow: Mapping[str, Any],
    *,
    sync_states: Sequence[Any] | None,
    canonical_match_ids: Mapping[int, int] | None = None,
    source_snapshot: Mapping[str, Any] | None = None,
    min_team_matches: int = 5,
    min_league_fixtures: int = 30,
) -> dict[str, Any]:
    """Build coverage from stored fixture IDs and explicit sync-state rows.

    A domain is complete only when its snapshot meets the configured minimum
    and every referenced fixture has a matching, complete, non-omitted sync
    record. Missing state rows are unknown (legacy rows are not assumed synced).
    """
    if not isinstance(shadow, Mapping):
        raise ValueError("shadow must be an object")
    if (not _positive_int(min_team_matches)
            or not _positive_int(min_league_fixtures)):
        raise ValueError("coverage minimums must be positive integers")
    predicted_at = _utc(shadow.get("predicted_at"))
    feature_cutoff = _utc(shadow.get("feature_cutoff"))
    if predicted_at is None:
        raise ValueError("shadow.predicted_at must be a valid timestamp")
    if feature_cutoff is None or feature_cutoff > predicted_at:
        raise ValueError("shadow.feature_cutoff must be valid and no later than predicted_at")
    feature = shadow.get("feature_snapshot")
    if not isinstance(feature, Mapping):
        raise ValueError("shadow.feature_snapshot must be an object")
    source = source_snapshot if source_snapshot is not None else shadow.get("source_snapshot", {})
    if not isinstance(source, Mapping):
        raise ValueError("shadow.source_snapshot must be an object")

    # The current SOC writer stores league fixture IDs in feature_snapshot,
    # but team-specific history IDs in source_snapshot. Keep those origins
    # explicit; never silently substitute one snapshot for the other.
    domains_spec = (
        ("home_team_xg_history", source, "home_team_fixture_ids", min_team_matches),
        ("away_team_xg_history", source, "away_team_fixture_ids", min_team_matches),
        ("league_baseline", feature, "league_fixture_ids", min_league_fixtures),
    )
    states_by_fixture: dict[int, list[Any]] = {}
    for state in sync_states or ():
        fixture_id = _get(state, "fixture_id")
        if _positive_int(fixture_id):
            states_by_fixture.setdefault(fixture_id, []).append(state)

    domains = []
    for name, snapshot, field, minimum in domains_spec:
        ids = snapshot.get(field)
        if not isinstance(ids, list) or any(not _positive_int(value) for value in ids):
            status = "unknown"
            fixture_ids = []
            reason = "fixture_ids_missing_or_invalid"
        elif len(ids) != len(set(ids)):
            status = "failed"
            fixture_ids = list(ids)
            reason = "duplicate_fixture_ids"
        elif len(ids) < minimum:
            status = "partial"
            fixture_ids = list(ids)
            reason = "below_minimum_fixture_count"
        else:
            fixture_ids = list(ids)
            statuses = []
            for fixture_id in fixture_ids:
                matches = states_by_fixture.get(fixture_id, [])
                expected_match_id = (
                    canonical_match_ids.get(fixture_id)
                    if isinstance(canonical_match_ids, Mapping) else None
                )
                if not matches or not _positive_int(expected_match_id):
                    statuses.append("unknown")
                    continue
                if len(matches) != 1:
                    # Multiple provider sync rows for one fixture are ambiguous
                    # under this API-Football-only evidence contract. Do not
                    # downgrade a contradictory duplicate to mere missing data.
                    statuses.append("failed")
                    continue
                state = matches[0]
                if _get(state, "match_id") != expected_match_id:
                    statuses.append("failed")
                    continue
                provider = _get(state, "provider")
                state_status = _get(state, "status")
                omitted = _get(state, "provider_omitted")
                state_match_id = _get(state, "match_id")
                state_updated_at = _utc(_get(state, "updated_at"))
                last_success_at = _utc(_get(state, "last_success_at"))
                # FixtureStatsSync is mutable. A row updated after this shadow
                # was generated cannot prove what the sync state was then.
                if state_updated_at is None or state_updated_at > feature_cutoff:
                    statuses.append("unknown")
                elif provider != "api_football" or not _positive_int(state_match_id):
                    statuses.append("failed")
                elif state_status == "failed":
                    statuses.append("failed")
                elif (state_status == "complete" and omitted is False
                      and last_success_at is not None and last_success_at <= feature_cutoff):
                    statuses.append("complete")
                elif state_status in {"partial", "provider_omitted"} or omitted is True:
                    statuses.append("partial")
                else:
                    statuses.append("unknown")
            if all(value == "complete" for value in statuses):
                status, reason = "complete", "all_fixture_sync_states_complete"
            elif "failed" in statuses:
                status, reason = "failed", "fixture_sync_failed_or_conflicting"
            elif "partial" in statuses:
                status, reason = "partial", "provider_omission_or_partial_sync"
            else:
                status, reason = "unknown", "missing_or_unverified_fixture_sync_state"
        domains.append({
            "name": name,
            "status": status,
            "fixture_count": len(fixture_ids),
            "fixture_ids": fixture_ids,
            "reason": reason,
        })

    statuses = [domain["status"] for domain in domains]
    if "failed" in statuses:
        overall = "failed"
    elif all(status == "complete" for status in statuses):
        overall = "complete"
    elif "partial" in statuses:
        overall = "partial"
    else:
        overall = "unknown"
    return {"overall_status": overall, "domains": domains}



def build_soccer_analysis_evidence(
    shadow: Mapping[str, Any],
    *,
    match: Any,
    home_team: Any,
    away_team: Any,
    fixture_match_ids: Sequence[int] | None,
    sync_states: Sequence[Any] | None,
    canonical_match_ids: Mapping[int, int] | None,
    min_team_matches: int = 5,
    min_league_fixtures: int = 30,
) -> dict[str, Any]:
    """Compose identity and coverage evidence without database or provider I/O.

    The caller must supply all rows from one consistent, read-only database
    snapshot. This function deliberately does not create or manage transactions.
    """
    if not isinstance(shadow, Mapping):
        raise ValueError("shadow must be an object")
    identity = build_soccer_identity_evidence(
        match,
        home_team=home_team,
        away_team=away_team,
        fixture_match_ids=fixture_match_ids,
    )
    coverage = build_soccer_coverage_evidence(
        shadow,
        sync_states=sync_states,
        canonical_match_ids=canonical_match_ids,
        min_team_matches=min_team_matches,
        min_league_fixtures=min_league_fixtures,
    )
    return {"match": identity, "coverage": coverage}
