import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.nba_history_reader import load_nba_observations_asof
from app.engine.nba_history_store import store_nba_game_observation
from app.engine.nba_ingestion import normalize_provider_game
from app.models import NBATeamGameObservation


UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 20, tzinfo=UTC)


def _pair(game_id, game_date, observed_at, home_points=112, away_points=106):
    payload = {
        "game_id": game_id, "game_date": game_date, "status": "final",
        "teams": [
            {"team_id": "A", "opponent_team_id": "B", "points": home_points,
             "field_goals_attempted": 88, "free_throws_attempted": 21,
             "offensive_rebounds": 10, "turnovers": 12},
            {"team_id": "B", "opponent_team_id": "A", "points": away_points,
             "field_goals_attempted": 84, "free_throws_attempted": 18,
             "offensive_rebounds": 8, "turnovers": 14},
        ],
    }
    return normalize_provider_game(payload, provider="feed-a", observed_at=observed_at)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[NBATeamGameObservation.__table__])
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_asof_reader_uses_latest_known_version_without_future_correction_leakage(db):
    first = _pair("g1", "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z")
    corrected = _pair("g1", "2026-12-01T00:00:00Z", "2026-12-10T00:00:00Z",
                      home_points=113)
    store_nba_game_observation(db, first)
    store_nba_game_observation(db, corrected)
    before_correction = load_nba_observations_asof(
        db, provider="feed-a", as_of=dt.datetime(2026, 12, 5, tzinfo=UTC)
    )
    after_correction = load_nba_observations_asof(
        db, provider="feed-a", as_of=CUTOFF
    )
    assert len(before_correction) == len(after_correction) == 2
    assert {row.points for row in before_correction if row.provider_team_id == "A"} == {112}
    assert {row.points for row in after_correction if row.provider_team_id == "A"} == {113}


def test_asof_reader_requires_provider_and_timezone_aware_cutoff(db):
    with pytest.raises(ValueError, match="provider"):
        load_nba_observations_asof(db, provider="", as_of=CUTOFF)
    with pytest.raises(ValueError, match="timezone-aware"):
        load_nba_observations_asof(
            db, provider="feed-a", as_of=dt.datetime(2026, 12, 20)
        )


def test_asof_reader_does_not_mix_providers_or_include_future_games(db):
    pair = _pair("g1", "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z")
    store_nba_game_observation(db, pair)
    future = _pair("g2", "2026-12-21T00:00:00Z", "2026-12-22T00:00:00Z")
    store_nba_game_observation(db, future)
    rows = load_nba_observations_asof(db, provider="feed-a", as_of=CUTOFF)
    assert {row.provider_game_id for row in rows} == {"g1"}
    assert load_nba_observations_asof(
        db, provider="another-feed", as_of=CUTOFF
    ) == []
