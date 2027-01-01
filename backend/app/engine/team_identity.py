"""Strict bitemporal team identity and player-team affiliation resolution.

Pure/offline only: no database, provider calls, fuzzy matching or writes.
Callers supply crosswalk and affiliation rows from an approved source.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping


def _aware_utc(value, label: str) -> dt.datetime:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{label} must be an ISO datetime") from exc
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value.astimezone(dt.timezone.utc)


def _positive_id(value, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _provider_id(value, label: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{label} must be a string or integer")
    result = str(value).strip()
    if not result or len(result) > 80:
        raise ValueError(f"{label} must be non-empty and at most 80 characters")
    return result


def _scope(provider: str, sport: str) -> tuple[str, str]:
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider is required")
    if not isinstance(sport, str) or not sport.strip():
        raise ValueError("sport is required")
    return provider.strip(), sport.strip().upper()


def resolve_team_identity(
    crosswalk_rows: list,
    *,
    provider: str,
    sport: str,
    provider_team_id,
    identity_valid_at: dt.datetime,
    known_at: dt.datetime,
) -> dict:
    """Resolve an exact provider team ID using bitemporal crosswalk rows.

    Rows contain provider, sport, provider_team_id, canonical_team_id,
    valid_from, valid_to (nullable), and recorded_at. Exactly one mapping
    must apply at identity_valid_at and have been recorded strictly before
    known_at. Optional event_id/supersedes_event_id support append-only
    corrections and event_type="revoke" removes an earlier event without
    rewriting it. Zero candidates are unresolved; overlapping active
    candidates conflict.
    """
    if not isinstance(crosswalk_rows, list):
        raise ValueError("crosswalk_rows must be a list")
    provider, sport = _scope(provider, sport)
    source_id = _provider_id(provider_team_id, "provider_team_id")
    valid_at = _aware_utc(identity_valid_at, "identity_valid_at")
    known_cutoff = _aware_utc(known_at, "known_at")
    scoped_rows = []
    superseded_event_ids = set()
    seen_event_ids = set()
    known_event_recorded_at = {}
    supersession_events = []
    for row in crosswalk_rows:
        if not isinstance(row, Mapping):
            raise ValueError("crosswalk row must be an object")
        if row.get("provider") != provider or row.get("sport") != sport:
            continue
        row_source_id = _provider_id(row.get("provider_team_id"), "crosswalk provider_team_id")
        if row_source_id != source_id:
            continue
        event_type = row.get("event_type", "mapping")
        if event_type not in {"mapping", "revoke"}:
            raise ValueError("crosswalk event_type must be mapping or revoke")
        event_id = row.get("event_id")
        if event_id is not None:
            if not isinstance(event_id, str) or not event_id.strip():
                raise ValueError("crosswalk event_id must be a non-empty string")
            if event_id in seen_event_ids:
                raise ValueError("crosswalk event_id must be unique")
            seen_event_ids.add(event_id)
        supersedes = row.get("supersedes_event_id")
        if supersedes is not None:
            if not isinstance(supersedes, str) or not supersedes.strip():
                raise ValueError("supersedes_event_id must be a non-empty string")
            if event_id is None:
                raise ValueError("a superseding crosswalk event requires event_id")
        if event_type == "revoke" and supersedes is None:
            raise ValueError("a revoke crosswalk event requires supersedes_event_id")
        recorded = _aware_utc(row.get("recorded_at"), "recorded_at")
        if recorded < known_cutoff:
            if event_id is not None:
                known_event_recorded_at[event_id] = recorded
            if supersedes is not None:
                superseded_event_ids.add(supersedes)
                supersession_events.append((supersedes, recorded))
            scoped_rows.append((row, recorded))

    for target_event_id, superseder_recorded_at in supersession_events:
        target_recorded_at = known_event_recorded_at.get(target_event_id)
        if target_recorded_at is None:
            raise ValueError("supersedes_event_id must reference an earlier event in the same crosswalk scope")
        if target_recorded_at >= superseder_recorded_at:
            raise ValueError("superseding event must be recorded after its target event")

    candidates = []
    for row, recorded in scoped_rows:
        if row.get("event_type", "mapping") == "revoke":
            continue
        event_id = row.get("event_id")
        if event_id is not None and event_id in superseded_event_ids:
            continue
        canonical_id = _positive_id(row.get("canonical_team_id"), "canonical_team_id")
        starts = _aware_utc(row.get("valid_from"), "valid_from")
        ends_raw = row.get("valid_to")
        ends = _aware_utc(ends_raw, "valid_to") if ends_raw is not None else None
        if ends is not None and ends <= starts:
            raise ValueError("crosswalk valid_to must be later than valid_from")
        if starts <= valid_at and (ends is None or valid_at < ends):
            candidates.append({
                "canonical_team_id": canonical_id,
                "valid_from": starts.isoformat(),
                "valid_to": ends.isoformat() if ends else None,
                "recorded_at": recorded.isoformat(),
                "event_id": event_id,
            })

    status = "unresolved" if not candidates else ("verified" if len(candidates) == 1 else "conflict")
    canonical_id = candidates[0]["canonical_team_id"] if status == "verified" else None
    return {
        "status": status,
        "provider": provider,
        "sport": sport,
        "provider_team_id": source_id,
        "canonical_team_id": canonical_id,
        "identity_valid_at": valid_at.isoformat(),
        "known_at": known_cutoff.isoformat(),
        "candidate_count": len(candidates),
    }


def resolve_player_team_affiliation(
    affiliation_rows: list,
    *,
    canonical_player_id: int,
    sport: str,
    identity_valid_at: dt.datetime,
    known_at: dt.datetime,
) -> dict:
    """Resolve a player's canonical team at a historical instant.

    Rows contain canonical_player_id, sport, canonical_team_id, valid_from,
    valid_to (nullable), and recorded_at. The player ID must already have
    been resolved through a verified player identity crosswalk. Team changes
    are represented by non-overlapping intervals. Optional event_id and
    supersedes_event_id support append-only corrections; event_type="revoke"
    can revoke an earlier affiliation without rewriting it.
    """
    if not isinstance(affiliation_rows, list):
        raise ValueError("affiliation_rows must be a list")
    player_id = _positive_id(canonical_player_id, "canonical_player_id")
    if not isinstance(sport, str) or not sport.strip():
        raise ValueError("sport is required")
    sport = sport.strip().upper()
    valid_at = _aware_utc(identity_valid_at, "identity_valid_at")
    known_cutoff = _aware_utc(known_at, "known_at")
    scoped_rows = []
    superseded_event_ids = set()
    seen_event_ids = set()
    known_event_recorded_at = {}
    supersession_events = []
    for row in affiliation_rows:
        if not isinstance(row, Mapping):
            raise ValueError("affiliation row must be an object")
        row_player_id = row.get("canonical_player_id")
        if (
            not isinstance(row_player_id, int)
            or isinstance(row_player_id, bool)
            or row_player_id <= 0
        ):
            raise ValueError("affiliation canonical_player_id must be a positive integer")
        if row_player_id != player_id or row.get("sport") != sport:
            continue
        event_type = row.get("event_type", "mapping")
        if event_type not in {"mapping", "revoke"}:
            raise ValueError("affiliation event_type must be mapping or revoke")
        event_id = row.get("event_id")
        if event_id is not None:
            if not isinstance(event_id, str) or not event_id.strip():
                raise ValueError("affiliation event_id must be a non-empty string")
            if event_id in seen_event_ids:
                raise ValueError("affiliation event_id must be unique")
            seen_event_ids.add(event_id)
        supersedes = row.get("supersedes_event_id")
        if supersedes is not None:
            if not isinstance(supersedes, str) or not supersedes.strip():
                raise ValueError("supersedes_event_id must be a non-empty string")
            if event_id is None:
                raise ValueError("a superseding affiliation event requires event_id")
        if event_type == "revoke" and supersedes is None:
            raise ValueError("a revoke affiliation event requires supersedes_event_id")
        recorded = _aware_utc(row.get("recorded_at"), "recorded_at")
        if recorded < known_cutoff:
            if event_id is not None:
                known_event_recorded_at[event_id] = recorded
            if supersedes is not None:
                superseded_event_ids.add(supersedes)
                supersession_events.append((supersedes, recorded))
            scoped_rows.append((row, recorded))

    for target_event_id, superseder_recorded_at in supersession_events:
        target_recorded_at = known_event_recorded_at.get(target_event_id)
        if target_recorded_at is None:
            raise ValueError("supersedes_event_id must reference an earlier event in the same crosswalk scope")
        if target_recorded_at >= superseder_recorded_at:
            raise ValueError("superseding event must be recorded after its target event")

    candidates = []
    for row, recorded in scoped_rows:
        if row.get("event_type", "mapping") == "revoke":
            continue
        event_id = row.get("event_id")
        if event_id is not None and event_id in superseded_event_ids:
            continue
        team_id = _positive_id(row.get("canonical_team_id"), "canonical_team_id")
        starts = _aware_utc(row.get("valid_from"), "valid_from")
        ends_raw = row.get("valid_to")
        ends = _aware_utc(ends_raw, "valid_to") if ends_raw is not None else None
        if ends is not None and ends <= starts:
            raise ValueError("crosswalk valid_to must be later than valid_from")
        if starts <= valid_at and (ends is None or valid_at < ends):
            candidates.append({
                "canonical_team_id": team_id,
                "valid_from": starts.isoformat(),
                "valid_to": ends.isoformat() if ends else None,
                "recorded_at": recorded.isoformat(),
                "event_id": event_id,
            })

    status = "unresolved" if not candidates else ("verified" if len(candidates) == 1 else "conflict")
    team_id = candidates[0]["canonical_team_id"] if status == "verified" else None
    return {
        "status": status,
        "canonical_player_id": player_id,
        "sport": sport,
        "canonical_team_id": team_id,
        "identity_valid_at": valid_at.isoformat(),
        "known_at": known_cutoff.isoformat(),
        "candidate_count": len(candidates),
    }
