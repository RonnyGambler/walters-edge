"""Read-only canonical projection of coherent NBA provider observations.

Provider observations remain immutable and provider-scoped. This module emits
separate derived pairs only when the latest as-of provider rows form one
reciprocal, same-version observation and all three identity claims resolve to
the exact canonical Match participant pair.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import func, select

from app.engine.provider_identity_claim_store import resolve_persisted_nba_game_identity
from app.models import NBATeamGameObservation

UTC = dt.timezone.utc


def _utc(value: dt.datetime) -> dt.datetime:
    """Validate caller-supplied cutoffs, which must carry an explicit timezone."""
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _database_utc(value: dt.datetime) -> dt.datetime:
    """Normalize persisted timestamps; SQLite drops DateTime timezone metadata."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True)
class CanonicalNBAObservationPair:
    provider: str
    provider_game_id: str
    canonical_match_id: int
    canonical_team_ids: tuple[int, int]
    observed_at: dt.datetime
    game_date: dt.datetime
    normalizer_version: str
    observation_ids: tuple[int, int]


def load_canonical_nba_observation_pairs(
    session,
    *,
    provider: str,
    as_of: dt.datetime,
    known_at: dt.datetime,
    lookback_days: int = 420,
    limit: int = 500,
) -> tuple[CanonicalNBAObservationPair, ...]:
    """Load coherent, verified NBA pairs without mutating source observations.

    as_of controls eligible game dates and identity-valid time. known_at controls
    which provider observations and identity claims were knowable. Both cutoffs
    are strict for observation timestamps and claim recorded_at.
    """
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    if isinstance(lookback_days, bool) or not isinstance(lookback_days, int) or lookback_days < 1:
        raise ValueError("lookback_days must be a positive integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    cutoff, known_cutoff = _utc(as_of), _utc(known_at)
    since = cutoff - dt.timedelta(days=lookback_days)

    ranked = (
        select(
            NBATeamGameObservation.id.label("observation_id"),
            func.row_number().over(
                partition_by=(
                    NBATeamGameObservation.provider_game_id,
                    NBATeamGameObservation.provider_team_id,
                ),
                order_by=(
                    NBATeamGameObservation.observed_at.desc(),
                    NBATeamGameObservation.id.desc(),
                ),
            ).label("version_rank"),
        )
        .where(
            NBATeamGameObservation.provider == provider,
            NBATeamGameObservation.observed_at < known_cutoff,
        )
        .subquery()
    )
    rows = session.scalars(
        select(NBATeamGameObservation)
        .join(ranked, NBATeamGameObservation.id == ranked.c.observation_id)
        .where(
            ranked.c.version_rank == 1,
            NBATeamGameObservation.game_date >= since,
            NBATeamGameObservation.game_date < cutoff,
            NBATeamGameObservation.status == "final",
        )
    ).all()

    grouped: dict[str, list] = {}
    for row in rows:
        grouped.setdefault(row.provider_game_id, []).append(row)

    projected = []
    for provider_game_id, pair in grouped.items():
        if len(pair) != 2:
            continue
        # Keep observation provenance and resolved team IDs in one deterministic order.
        pair.sort(key=lambda row: row.provider_team_id)
        first, second = pair
        if not all((
            first.provider_team_id,
            second.provider_team_id,
            first.opponent_provider_team_id,
            second.opponent_provider_team_id,
            first.normalizer_version,
            second.normalizer_version,
        )):
            continue
        if first.provider_team_id == second.provider_team_id:
            continue
        if (
            first.opponent_provider_team_id != second.provider_team_id
            or second.opponent_provider_team_id != first.provider_team_id
            or _database_utc(first.game_date) != _database_utc(second.game_date)
            or _database_utc(first.observed_at) != _database_utc(second.observed_at)
            or first.normalizer_version != second.normalizer_version
        ):
            continue

        # Observation rows are not guaranteed to encode home/away orientation.
        # The resolver validates the unordered canonical participant pair.
        identity = resolve_persisted_nba_game_identity(
            session,
            provider=provider,
            provider_game_id=provider_game_id,
            provider_home_team_id=first.provider_team_id,
            provider_away_team_id=second.provider_team_id,
            identity_valid_at=_database_utc(first.game_date),
            known_at=known_cutoff,
        )
        if identity.status != "verified" or identity.canonical_match_id is None:
            continue
        projected.append(CanonicalNBAObservationPair(
            provider=provider,
            provider_game_id=provider_game_id,
            canonical_match_id=identity.canonical_match_id,
            canonical_team_ids=identity.canonical_team_ids,
            observed_at=_database_utc(first.observed_at),
            game_date=_database_utc(first.game_date),
            normalizer_version=first.normalizer_version,
            observation_ids=(first.id, second.id),
        ))

    projected.sort(key=lambda item: (item.game_date, item.provider_game_id), reverse=True)
    return tuple(projected[:limit])
