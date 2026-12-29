"""Append-only persistence for normalized NBA team-game observations.

The caller owns the transaction. Repeated identical observations are idempotent;
a changed payload at the same provider/game/team/observed_at key is rejected.
Corrections must arrive as a new observation timestamp, preserving as-of history.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .nba_data_contract import NBATeamGame, validate_team_game
from .nba_ingestion import NORMALIZER_VERSION
from ..models import NBATeamGameObservation


def _utc(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("NBA observation timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def _same_stored_value(existing, expected):
    if isinstance(expected, datetime) and isinstance(existing, datetime):
        # SQLite drops timezone metadata for DateTime(timezone=True); treat its
        # naive round-trip as UTC because writes are normalized before storage.
        if existing.tzinfo is None:
            existing = existing.replace(tzinfo=timezone.utc)
        return existing.astimezone(timezone.utc) == expected.astimezone(timezone.utc)
    return existing == expected


def store_nba_game_observation(
    db: Session,
    rows: Iterable[NBATeamGame],
    *,
    normalizer_version: str = NORMALIZER_VERSION,
) -> int:
    """Store both team rows atomically within the caller's transaction.

    Returns the number of newly inserted team rows. Does not commit or perform
    provider I/O. The two rows must describe one reciprocal completed game.
    """
    if not isinstance(normalizer_version, str) or not normalizer_version.strip():
        raise ValueError("normalizer_version is required")
    pair = tuple(rows)
    if len(pair) != 2:
        raise ValueError("exactly two team rows are required")
    a, b = (validate_team_game(row) for row in pair)
    if (
        a.provider != b.provider
        or a.provider_game_id != b.provider_game_id
        or a.provider_team_id != b.opponent_provider_team_id
        or b.provider_team_id != a.opponent_provider_team_id
        or _utc(a.game_date) != _utc(b.game_date)
        or _utc(a.observed_at) != _utc(b.observed_at)
    ):
        raise ValueError("rows must be a reciprocal, same-provider game observation")

    inserted = 0
    for row in (a, b):
        observed_at = _utc(row.observed_at)
        values = {
            "provider": row.provider,
            "provider_game_id": row.provider_game_id,
            "provider_team_id": row.provider_team_id,
            "opponent_provider_team_id": row.opponent_provider_team_id,
            "game_date": _utc(row.game_date),
            "observed_at": observed_at,
            "status": row.status.lower(),
            "points": row.points,
            "field_goals_attempted": row.field_goals_attempted,
            "free_throws_attempted": row.free_throws_attempted,
            "offensive_rebounds": row.offensive_rebounds,
            "turnovers": row.turnovers,
            "normalizer_version": normalizer_version.strip(),
        }
        existing = db.scalar(
            select(NBATeamGameObservation).where(
                NBATeamGameObservation.provider == row.provider,
                NBATeamGameObservation.provider_game_id == row.provider_game_id,
                NBATeamGameObservation.provider_team_id == row.provider_team_id,
                NBATeamGameObservation.observed_at == observed_at,
            )
        )
        if existing is not None:
            if any(not _same_stored_value(getattr(existing, key), value) for key, value in values.items()):
                raise ValueError("conflicting NBA observation at an existing provider timestamp")
            continue
        db.add(NBATeamGameObservation(**values))
        db.flush()
        inserted += 1
    return inserted
