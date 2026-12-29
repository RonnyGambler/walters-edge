import datetime as dt

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.nba_history_store import store_nba_game_observation
from app.engine.nba_ingestion import normalize_provider_game
from app.models import NBATeamGameObservation


UTC = dt.timezone.utc


def _pair(observed_at="2026-12-10T03:00:00Z", home_points=112, away_points=106):
    payload = {
        "game_id": "nba-game-77",
        "game_date": "2026-12-10T00:00:00Z",
        "status": "final",
        "teams": [
            {"team_id": "home-1", "opponent_team_id": "away-2", "points": home_points,
             "field_goals_attempted": 88, "free_throws_attempted": 21,
             "offensive_rebounds": 10, "turnovers": 12},
            {"team_id": "away-2", "opponent_team_id": "home-1", "points": away_points,
             "field_goals_attempted": 84, "free_throws_attempted": 18,
             "offensive_rebounds": 8, "turnovers": 14},
        ],
    }
    return normalize_provider_game(payload, provider="test-feed", observed_at=observed_at)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[NBATeamGameObservation.__table__])
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_store_is_append_only_and_idempotent(db):
    pair = _pair()
    assert store_nba_game_observation(db, pair) == 2
    assert store_nba_game_observation(db, pair) == 0
    db.flush()
    rows = db.scalars(select(NBATeamGameObservation)).all()
    assert len(rows) == 2
    assert {row.provider_team_id for row in rows} == {"home-1", "away-2"}


def test_correction_is_a_new_observation_not_an_overwrite(db):
    first = _pair()
    corrected = _pair(observed_at="2026-12-11T03:00:00Z", home_points=113)
    assert store_nba_game_observation(db, first) == 2
    assert store_nba_game_observation(db, corrected) == 2
    db.flush()
    rows = db.scalars(
        select(NBATeamGameObservation).where(
            NBATeamGameObservation.provider_team_id == "home-1"
        ).order_by(NBATeamGameObservation.observed_at)
    ).all()
    assert [row.points for row in rows] == [112, 113]
    assert len(rows) == 2


def test_conflicting_payload_at_same_provider_timestamp_is_rejected(db):
    assert store_nba_game_observation(db, _pair()) == 2
    with pytest.raises(ValueError, match="conflicting NBA observation"):
        store_nba_game_observation(db, _pair(home_points=115))


def test_store_requires_complete_reciprocal_pair_and_aware_timestamps(db):
    pair = _pair()
    with pytest.raises(ValueError, match="exactly two"):
        store_nba_game_observation(db, pair[:1])
    with pytest.raises(ValueError, match="reciprocal"):
        store_nba_game_observation(db, (pair[0], pair[0]))
    naive = pair[0].__class__(
        **{**pair[0].__dict__, "observed_at": dt.datetime(2026, 12, 10)}
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        store_nba_game_observation(db, (naive, pair[1]))
