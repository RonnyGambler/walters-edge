"""Read-only adapter for bitemporal provider identity claim events.

The adapter loads the complete visible history for one exact provider key.
It never chooses a winning row in SQL and never mutates observations or claims.
SQLite drops timezone metadata for DateTime(timezone=True), so naive values
returned by SQLite are interpreted as UTC; writes must be UTC-normalized.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.identity_claim_events import (
    IdentityClaimEvent,
    IdentityClaimResolution,
    resolve_identity_claim_events,
)
from app.models import ProviderIdentityClaimEvent


_PERSISTED_ENTITY_TYPES = frozenset({"team", "game"})


def _utc_aware(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp arguments must be timezone-aware")
    return value.astimezone(timezone.utc)


def _database_timestamp(value: datetime) -> datetime:
    # PostgreSQL returns aware timestamps. SQLite strips tzinfo, while all
    # persisted application timestamps are normalized to UTC before writing.
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def load_provider_identity_claim_events(
    session: Session,
    *,
    sport: str,
    entity_type: str,
    provider: str,
    external_id: str,
    known_at: datetime,
) -> tuple[IdentityClaimEvent, ...]:
    """Load every exact-key claim recorded strictly before known_at."""
    if entity_type not in _PERSISTED_ENTITY_TYPES:
        raise ValueError("persisted provider identity entity_type must be team or game")
    cutoff = _utc_aware(known_at)
    statement = (
        select(ProviderIdentityClaimEvent)
        .where(
            ProviderIdentityClaimEvent.sport == sport,
            ProviderIdentityClaimEvent.entity_type == entity_type,
            ProviderIdentityClaimEvent.provider == provider,
            ProviderIdentityClaimEvent.external_id == external_id,
            ProviderIdentityClaimEvent.recorded_at < cutoff,
        )
        .order_by(
            ProviderIdentityClaimEvent.recorded_at,
            ProviderIdentityClaimEvent.event_id,
        )
    )
    rows = session.scalars(statement).all()
    events = []
    for row in rows:
        canonical_id = (
            row.canonical_team_id if entity_type == "team"
            else row.canonical_match_id
        )
        events.append(IdentityClaimEvent(
            event_id=row.event_id,
            sport=row.sport,
            entity_type=row.entity_type,
            provider=row.provider,
            external_id=row.external_id,
            status=row.status,
            valid_from=_database_timestamp(row.valid_from),
            valid_to=(
                _database_timestamp(row.valid_to) if row.valid_to is not None else None
            ),
            recorded_at=_database_timestamp(row.recorded_at),
            evidence_ref=row.evidence_ref,
            source=row.source,
            reviewer=row.reviewer,
            supersedes_event_id=row.supersedes_event_id,
            canonical_id=canonical_id,
        ))
    return tuple(events)


def resolve_provider_identity_claim(
    session: Session,
    *,
    sport: str,
    entity_type: str,
    provider: str,
    external_id: str,
    identity_valid_at: datetime,
    known_at: datetime,
) -> IdentityClaimResolution:
    """Resolve one identity from the complete persisted event history."""
    events = load_provider_identity_claim_events(
        session,
        sport=sport,
        entity_type=entity_type,
        provider=provider,
        external_id=external_id,
        known_at=known_at,
    )
    return resolve_identity_claim_events(
        events,
        sport=sport,
        entity_type=entity_type,
        provider=provider,
        external_id=external_id,
        identity_valid_at=identity_valid_at,
        known_at=known_at,
    )
