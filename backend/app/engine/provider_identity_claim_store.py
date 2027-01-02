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

from app.engine.identity_crosswalk import IdentityRecord
from app.engine.nba_game_identity import (
    NBAGameIdentityResolution,
    resolve_nba_game_identity,
)
from app.engine.identity_claim_events import (
    IdentityClaimEvent,
    IdentityClaimResolution,
    resolve_identity_claim_events,
)
from app.models import Match, ProviderIdentityClaimEvent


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
    # Apply the bitemporal cutoff after loading the exact-key rows. SQLite's
    # DateTime adapter serializes raw SQL inserts and SQLAlchemy-bound datetime
    # values with different fractional-second formatting, so lexical SQL
    # comparison can incorrectly include an event exactly at the cutoff.
    # Normalize both sides to UTC and enforce strict ordering in Python.
    statement = (
        select(ProviderIdentityClaimEvent)
        .where(
            ProviderIdentityClaimEvent.sport == sport,
            ProviderIdentityClaimEvent.entity_type == entity_type,
            ProviderIdentityClaimEvent.provider == provider,
            ProviderIdentityClaimEvent.external_id == external_id,
        )
        .order_by(
            ProviderIdentityClaimEvent.recorded_at,
            ProviderIdentityClaimEvent.event_id,
        )
    )
    rows = session.scalars(statement).all()
    events = []
    for row in rows:
        recorded_at = _database_timestamp(row.recorded_at)
        if recorded_at >= cutoff:
            continue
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
            recorded_at=recorded_at,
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



def resolve_persisted_nba_game_identity(
    session: Session,
    *,
    provider: str,
    provider_game_id: str,
    provider_home_team_id: str,
    provider_away_team_id: str,
    identity_valid_at: datetime,
    known_at: datetime,
) -> NBAGameIdentityResolution:
    """Build a read-only canonical NBA game projection from persisted claims."""
    valid_at = _utc_aware(identity_valid_at)
    known_cutoff = _utc_aware(known_at)
    key_specs = (
        ("game", provider_game_id),
        ("team", provider_home_team_id),
        ("team", provider_away_team_id),
    )
    projected_records: list[IdentityRecord] = []
    for entity_type, external_id in key_specs:
        resolution = resolve_provider_identity_claim(
            session,
            sport="NBA",
            entity_type=entity_type,
            provider=provider,
            external_id=external_id,
            identity_valid_at=valid_at,
            known_at=known_cutoff,
        )
        if resolution.status != "verified":
            return NBAGameIdentityResolution(
                resolution.status,
                reason=f"{entity_type}_identity_{resolution.status}",
            )
        projected_records.append(IdentityRecord(
            sport="NBA",
            entity_type=entity_type,
            provider=provider,
            external_id=external_id,
            internal_id=resolution.canonical_id,
            status="verified",
            valid_from=valid_at,
        ))

    canonical_match_id = projected_records[0].internal_id
    match = session.execute(
        select(Match.id, Match.sport, Match.home_id, Match.away_id)
        .where(Match.id == canonical_match_id)
    ).one_or_none()
    canonical_match = (
        {
            "id": match.id,
            "sport": match.sport,
            "home_team_id": match.home_id,
            "away_team_id": match.away_id,
        }
        if match is not None else None
    )
    return resolve_nba_game_identity(
        projected_records,
        provider=provider,
        provider_game_id=provider_game_id,
        provider_home_team_id=provider_home_team_id,
        provider_away_team_id=provider_away_team_id,
        as_of=valid_at,
        canonical_match=canonical_match,
    )
