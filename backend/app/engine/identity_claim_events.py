"""Append-only, bitemporal identity claim event resolution.

The module is deliberately persistence-agnostic. Adapters must supply the full
visible event history for an exact namespaced provider key; SQL must not pick a
winner or hide competing claims before this resolver sees them.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable


CLAIM_STATUSES = frozenset({"verified", "unresolved", "conflict", "revoked"})
CLAIM_ENTITY_TYPES = frozenset({"team", "player", "game"})


@dataclass(frozen=True)
class IdentityClaimEvent:
    event_id: str
    sport: str
    entity_type: str
    provider: str
    external_id: str
    status: str
    valid_from: datetime
    recorded_at: datetime
    evidence_ref: str
    source: str
    canonical_id: int | None = None
    valid_to: datetime | None = None
    reviewer: str | None = None
    supersedes_event_id: str | None = None


@dataclass(frozen=True)
class IdentityClaimResolution:
    status: str
    canonical_id: int | None = None
    event_id: str | None = None
    candidate_ids: tuple[int, ...] = ()


def _aware(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")


def _validate_event(event: IdentityClaimEvent) -> None:
    if not isinstance(event, IdentityClaimEvent):
        raise TypeError("events must contain IdentityClaimEvent values")
    for field in ("event_id", "sport", "entity_type", "provider", "external_id",
                  "evidence_ref", "source"):
        value = getattr(event, field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
    if event.reviewer is not None and (
        not isinstance(event.reviewer, str) or not event.reviewer.strip()
    ):
        raise ValueError("reviewer must be a non-empty string when supplied")
    if event.entity_type not in CLAIM_ENTITY_TYPES:
        raise ValueError("unsupported provider identity entity_type")
    if event.status not in CLAIM_STATUSES:
        raise ValueError("unsupported identity claim status")
    if event.status == "verified":
        if (isinstance(event.canonical_id, bool)
                or not isinstance(event.canonical_id, int) or event.canonical_id <= 0):
            raise ValueError("verified claim requires a positive canonical_id")
    elif event.canonical_id is not None:
        raise ValueError("non-verified claim cannot expose a canonical_id")
    _aware(event.valid_from, "valid_from")
    _aware(event.recorded_at, "recorded_at")
    if event.valid_to is not None:
        _aware(event.valid_to, "valid_to")
        if event.valid_to <= event.valid_from:
            raise ValueError("valid_to must be later than valid_from")
    if event.supersedes_event_id is not None and (
        not isinstance(event.supersedes_event_id, str) or not event.supersedes_event_id.strip()
    ):
        raise ValueError("supersedes_event_id must be a non-empty string when supplied")


def resolve_identity_claim_events(
    events: Iterable[IdentityClaimEvent],
    *,
    sport: str,
    entity_type: str,
    provider: str,
    external_id: str,
    identity_valid_at: datetime,
    known_at: datetime,
) -> IdentityClaimResolution:
    """Resolve exact identity using domain-valid and system-known time axes.

    Only events recorded strictly before known_at are visible. Supersession is
    append-only: an applicable successor hides its predecessor at the requested
    identity-valid time, while preserving the predecessor for earlier intervals.
    Branching, missing parents, cross-key links, and non-monotonic links fail
    closed. Independent non-overlapping validity intervals remain representable.
    """
    for field, value in (("sport", sport), ("entity_type", entity_type),
                         ("provider", provider), ("external_id", external_id)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
    _aware(identity_valid_at, "identity_valid_at")
    _aware(known_at, "known_at")

    visible = []
    for event in events:
        _validate_event(event)
        if (event.sport == sport and event.entity_type == entity_type
                and event.provider == provider and event.external_id == external_id
                and event.recorded_at < known_at):
            visible.append(event)

    by_id = {}
    for event in visible:
        if event.event_id in by_id:
            return IdentityClaimResolution("conflict")
        by_id[event.event_id] = event
    if not visible:
        return IdentityClaimResolution("unresolved")

    children: dict[str, list[IdentityClaimEvent]] = {}
    for event in visible:
        parent_id = event.supersedes_event_id
        if parent_id is None:
            continue
        parent = by_id.get(parent_id)
        if parent is None:
            return IdentityClaimResolution("conflict")
        if (parent.sport, parent.entity_type, parent.provider, parent.external_id) != (
            event.sport, event.entity_type, event.provider, event.external_id
        ):
            return IdentityClaimResolution("conflict")
        if event.recorded_at <= parent.recorded_at:
            return IdentityClaimResolution("conflict")
        children.setdefault(parent_id, []).append(event)
    if any(len(successors) > 1 for successors in children.values()):
        return IdentityClaimResolution("conflict")

    applicable = [
        event for event in visible
        if event.valid_from <= identity_valid_at
        and (event.valid_to is None or identity_valid_at < event.valid_to)
    ]
    applicable_ids = {event.event_id for event in applicable}
    # A successor supersedes its parent only while the successor's own
    # valid-time interval applies. A claim beginning in the future must not
    # erase the predecessor when reconstructing an earlier identity state.
    superseded_applicable_ids = {
        parent_id
        for parent_id, successors in children.items()
        if parent_id in applicable_ids
        and any(successor.event_id in applicable_ids for successor in successors)
    }
    applicable = [
        event for event in applicable
        if event.event_id not in superseded_applicable_ids
    ]
    if len(applicable) > 1:
        candidates = tuple(sorted({
            event.canonical_id for event in applicable
            if event.status == "verified" and event.canonical_id is not None
        }))
        return IdentityClaimResolution("conflict", candidate_ids=candidates)
    if not applicable:
        return IdentityClaimResolution("unresolved")

    event = applicable[0]
    if event.status == "verified":
        return IdentityClaimResolution("verified", event.canonical_id, event.event_id,
                                       (event.canonical_id,))
    return IdentityClaimResolution(event.status, event_id=event.event_id)
