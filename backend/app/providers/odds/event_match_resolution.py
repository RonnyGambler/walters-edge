"""Pure, fail-closed provider-event to canonical-Match resolver (Gate F2).

No database access, fuzzy names, provider calls, or writes. Callers must supply
previously verified provider-team -> canonical-Team identities.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass(frozen=True)
class EventEvidence:
    provider: str
    provider_event_id: str
    sport: str
    league: str
    kickoff: dt.datetime
    home_team_id: int
    away_team_id: int
    neutral: bool = False


@dataclass(frozen=True)
class CanonicalMatchEvidence:
    match_id: int
    sport: str
    league: str
    kickoff: dt.datetime
    home_team_id: int
    away_team_id: int
    neutral: bool = False
    # Present only when this exact provider/event namespace was independently
    # verified and registered. Never populate it from a guessed ext_id.
    exact_provider: Optional[str] = None
    exact_provider_event_id: Optional[str] = None


@dataclass(frozen=True)
class Resolution:
    status: str  # resolved | rejected | ambiguous
    method: Optional[str]
    match_id: Optional[int]
    reason: str


def _valid_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _aware(value: object) -> bool:
    return (
        isinstance(value, dt.datetime)
        and value.tzinfo is not None
        and value.utcoffset() is not None
    )


def resolve_provider_event(
    event: EventEvidence,
    candidates: Iterable[CanonicalMatchEvidence],
    *,
    kickoff_tolerance: dt.timedelta,
) -> Resolution:
    """Resolve only exact namespace or fully corroborated canonical team evidence.

    Cross-provider resolution requires exact sport/league, same ordered canonical
    team IDs, same neutral-site flag, timezone-aware kickoff and a caller-selected
    non-negative tolerance. Fuzzy names and kickoff-only matches are never used.
    Multiple matching candidates are rejected as ambiguous.
    """
    if not _valid_text(event.provider) or not _valid_text(event.provider_event_id):
        return Resolution("rejected", None, None, "missing_provider_event_identity")
    if not _valid_text(event.sport) or not _valid_text(event.league):
        return Resolution("rejected", None, None, "missing_sport_or_league")
    if not _aware(event.kickoff):
        return Resolution("rejected", None, None, "event_kickoff_not_timezone_aware")
    if not _valid_id(event.home_team_id) or not _valid_id(event.away_team_id):
        return Resolution("rejected", None, None, "invalid_canonical_team_identity")
    if event.home_team_id == event.away_team_id:
        return Resolution("rejected", None, None, "same_home_and_away_team")
    if not isinstance(event.neutral, bool):
        return Resolution("rejected", None, None, "invalid_neutral_flag")
    if not isinstance(kickoff_tolerance, dt.timedelta) or kickoff_tolerance < dt.timedelta(0):
        return Resolution("rejected", None, None, "invalid_kickoff_tolerance")

    try:
        rows = tuple(candidates)
    except TypeError:
        return Resolution("rejected", None, None, "candidates_not_iterable")

    if any(not isinstance(row, CanonicalMatchEvidence) for row in rows):
        return Resolution("rejected", None, None, "invalid_candidate_record")

    # Validate the complete candidate set before matching. Silently skipping a
    # malformed row could turn an incomplete/contradictory inventory into a
    # false unique match.
    seen_match_ids = set()
    for row in rows:
        if (
            not _valid_id(row.match_id)
            or not _valid_text(row.sport)
            or not _valid_text(row.league)
            or not _aware(row.kickoff)
            or not _valid_id(row.home_team_id)
            or not _valid_id(row.away_team_id)
            or row.home_team_id == row.away_team_id
            or not isinstance(row.neutral, bool)
        ):
            return Resolution("rejected", None, None, "invalid_candidate_evidence")
        if row.match_id in seen_match_ids:
            return Resolution("ambiguous", None, None, "duplicate_canonical_match_candidate")
        seen_match_ids.add(row.match_id)
        if (row.exact_provider is None) != (row.exact_provider_event_id is None):
            return Resolution("rejected", None, None, "incomplete_exact_provider_event_identity")
        if row.exact_provider is not None and (
            not _valid_text(row.exact_provider)
            or not _valid_text(row.exact_provider_event_id)
        ):
            return Resolution("rejected", None, None, "invalid_exact_provider_event_identity")

    exact = [
        row for row in rows
        if row.exact_provider == event.provider
        and row.exact_provider_event_id == event.provider_event_id
    ]
    if len(exact) > 1:
        return Resolution("ambiguous", "provider_event_exact", None, "duplicate_exact_provider_event_mapping")
    if len(exact) == 1:
        row = exact[0]
        if not _valid_id(row.match_id):
            return Resolution("rejected", "provider_event_exact", None, "invalid_canonical_match_id")
        if (
            row.sport != event.sport
            or row.league != event.league
            or row.home_team_id != event.home_team_id
            or row.away_team_id != event.away_team_id
            or row.neutral != event.neutral
            or not _aware(row.kickoff)
            or abs(row.kickoff.astimezone(dt.timezone.utc) - event.kickoff.astimezone(dt.timezone.utc))
            > kickoff_tolerance
        ):
            return Resolution("rejected", "provider_event_exact", None, "exact_id_metadata_conflict")
        return Resolution("resolved", "provider_event_exact", row.match_id, "exact_verified_provider_event_identity")

    matches = []
    for row in rows:
        if (
            row.sport != event.sport
            or row.league != event.league
            or row.home_team_id != event.home_team_id
            or row.away_team_id != event.away_team_id
            or row.neutral != event.neutral
            or not _aware(row.kickoff)
        ):
            continue
        if abs(row.kickoff.astimezone(dt.timezone.utc) - event.kickoff.astimezone(dt.timezone.utc)) <= kickoff_tolerance:
            matches.append(row)

    if len(matches) > 1:
        return Resolution("ambiguous", "verified_team_event_metadata", None, "multiple_canonical_matches_satisfy_evidence")
    if not matches:
        return Resolution("rejected", None, None, "insufficient_or_conflicting_identity_evidence")
    row = matches[0]
    if not _valid_id(row.match_id):
        return Resolution("rejected", "verified_team_event_metadata", None, "invalid_canonical_match_id")
    return Resolution("resolved", "verified_team_event_metadata", row.match_id, "ordered_team_ids_league_sport_neutral_and_kickoff_match")
