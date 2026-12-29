"""As-of reader for append-only NBA team-game observations."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import NBATeamGameObservation
from .nba_data_contract import NBATeamGame, paired_games


def load_nba_observations_asof(
    db: Session,
    *,
    provider: str,
    as_of: datetime,
    team_ids: tuple[str, ...] | list[str] | None = None,
) -> list[NBATeamGame]:
    """Load each provider/game/team's latest known version strictly before cutoff.

    Provider is mandatory to prevent double-counting the same game across feeds.
    A later correction is invisible to an earlier cutoff. This function is
    read-only and returns canonical rows; it never activates a live model.
    """
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("one explicit provider is required")
    if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    cutoff = as_of.astimezone(timezone.utc)
    stmt = select(NBATeamGameObservation).where(
        NBATeamGameObservation.provider == provider.strip(),
        NBATeamGameObservation.game_date < cutoff,
        NBATeamGameObservation.observed_at < cutoff,
    )
    if team_ids is not None:
        normalized = tuple(sorted({str(value).strip() for value in team_ids if str(value).strip()}))
        if not normalized or len(normalized) != len(team_ids):
            raise ValueError("team_ids must contain explicit non-empty identifiers")
        stmt = stmt.where(NBATeamGameObservation.provider_team_id.in_(normalized))
    stmt = stmt.order_by(
        NBATeamGameObservation.provider_game_id,
        NBATeamGameObservation.provider_team_id,
        NBATeamGameObservation.observed_at.desc(),
        NBATeamGameObservation.id.desc(),
    )
    selected = {}
    for row in db.scalars(stmt):
        key = (row.provider_game_id, row.provider_team_id)
        selected.setdefault(key, row)

    result = [
        NBATeamGame(
            provider=row.provider,
            provider_game_id=row.provider_game_id,
            provider_team_id=row.provider_team_id,
            opponent_provider_team_id=row.opponent_provider_team_id,
            game_date=row.game_date.replace(tzinfo=timezone.utc)
            if row.game_date.tzinfo is None else row.game_date,
            observed_at=row.observed_at.replace(tzinfo=timezone.utc)
            if row.observed_at.tzinfo is None else row.observed_at,
            status=row.status,
            points=row.points,
            field_goals_attempted=row.field_goals_attempted,
            free_throws_attempted=row.free_throws_attempted,
            offensive_rebounds=row.offensive_rebounds,
            turnovers=row.turnovers,
        )
        for row in selected.values()
    ]
    # Keep only complete, reciprocal pairs. Partial team filters naturally
    # produce no pair unless both sides were explicitly requested.
    pairs = paired_games(result, as_of=cutoff)
    return [row for pair in pairs for row in pair]
