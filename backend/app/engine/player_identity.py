"""Strict bitemporal provider-to-canonical player identity resolution.

Pure/offline only: no database, provider calls, fuzzy name matching or writes.
The caller supplies crosswalk rows already loaded from an approved source.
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


def _provider_id(value, label: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{label} must be a string or integer")
    result = str(value).strip()
    if not result or len(result) > 80:
        raise ValueError(f"{label} must be non-empty and at most 80 characters")
    return result


def resolve_player_identity(
    crosswalk_rows: list,
    *,
    provider: str,
    sport: str,
    provider_player_id,
    identity_valid_at: dt.datetime,
    known_at: dt.datetime,
) -> dict:
    """Resolve one exact provider player ID using bitemporal crosswalk rows.

    Row fields:
      provider, sport, provider_player_id, canonical_player_id,
      valid_from, valid_to (nullable), recorded_at.

    valid_from/valid_to describe when the identity mapping applies in the
    source domain; recorded_at describes when WolfEdge knew the mapping.
    Optional event_id/supersedes_event_id fields support append-only corrections:
    a later mapping event can supersede an earlier event, and event_type="revoke"
    can revoke one without replacement. A supersession recorded at/after
    known_at is invisible. Exactly one active row must apply at both times.
    Zero matches are unresolved; overlapping active rows are conflicts.
    No name fallback.
    """
    if not isinstance(crosswalk_rows, list):
        raise ValueError("crosswalk_rows must be a list")
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider is required")
    if not isinstance(sport, str) or not sport.strip():
        raise ValueError("sport is required")
    provider = provider.strip()
    sport = sport.strip().upper()
    source_id = _provider_id(provider_player_id, "provider_player_id")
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
        row_source_id = _provider_id(row.get("provider_player_id"), "crosswalk provider_player_id")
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
        canonical_id = row.get("canonical_player_id")
        if not isinstance(canonical_id, int) or isinstance(canonical_id, bool) or canonical_id <= 0:
            raise ValueError("crosswalk canonical_player_id must be a positive integer")
        starts = _aware_utc(row.get("valid_from"), "valid_from")
        ends_raw = row.get("valid_to")
        ends = _aware_utc(ends_raw, "valid_to") if ends_raw is not None else None
        if ends is not None and ends <= starts:
            raise ValueError("crosswalk valid_to must be later than valid_from")
        if starts <= valid_at and (ends is None or valid_at < ends):
            candidates.append({
                "canonical_player_id": canonical_id,
                "valid_from": starts.isoformat(),
                "valid_to": ends.isoformat() if ends else None,
                "recorded_at": recorded.isoformat(),
                "event_id": event_id,
            })

    canonical_ids = {row["canonical_player_id"] for row in candidates}
    if not candidates:
        status = "unresolved"
        canonical_id = None
    elif len(canonical_ids) != 1 or len(candidates) != 1:
        status = "conflict"
        canonical_id = None
    else:
        status = "verified"
        canonical_id = candidates[0]["canonical_player_id"]

    return {
        "status": status,
        "provider": provider,
        "sport": sport,
        "provider_player_id": source_id,
        "canonical_player_id": canonical_id,
        "identity_valid_at": valid_at.isoformat(),
        "known_at": known_cutoff.isoformat(),
        "candidate_count": len(candidates),
    }
