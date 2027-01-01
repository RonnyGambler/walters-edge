import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.nba_efficiency_data import (load_nba_team_efficiency, load_nba_league_efficiency)
from app.models import NBATeamGameObservation


UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 29, 12, tzinfo=UTC)


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def _row(db, game_id, team, opponent, *, days_ago=10, observed_days_ago=9,
         status="final", points=110, fga=85, fta=20, orb=10, turnovers=12,
         version="v1"):
    db.add(NBATeamGameObservation(
        provider="test-provider", provider_game_id=str(game_id),
        provider_team_id=team, opponent_provider_team_id=opponent,
        game_date=CUTOFF - dt.timedelta(days=days_ago),
        observed_at=CUTOFF - dt.timedelta(days=observed_days_ago),
        status=status, points=points, field_goals_attempted=fga,
        free_throws_attempted=fta, offensive_rebounds=orb,
        turnovers=turnovers, normalizer_version=version,
    ))


def _game(db, game_id, *, days_ago=10, home_points=110, away_points=100):
    _row(db, game_id, "A", "B", days_ago=days_ago, points=home_points)
    _row(db, game_id, "B", "A", days_ago=days_ago, points=away_points)


def test_team_loader_uses_only_paired_final_games_known_before_cutoff():
    with Session(_db()) as db:
        for index in range(6):
            _game(db, index + 1, days_ago=10 + index)
        # Not eligible: game starts at cutoff, observation arrives after cutoff,
        # game is not final, or paired opponent row is missing.
        _row(db, 20, "A", "B", days_ago=0, observed_days_ago=1)
        _row(db, 21, "A", "B", days_ago=3, observed_days_ago=-1)
        _row(db, 22, "A", "B", days_ago=4, status="scheduled")
        _row(db, 23, "A", "B", days_ago=5)
        db.flush()

        result = load_nba_team_efficiency(
            db, "test-provider", "A", CUTOFF, min_games=5
        )
        assert result is not None
        assert result.games == 6
        assert set(result.game_ids) == {str(i) for i in range(1, 7)}
        assert result.as_of == CUTOFF
        assert result.offensive_rating > 0
        assert result.defensive_rating > 0
        assert result.pace > 0


def test_later_correction_does_not_leak_into_earlier_cutoff():
    with Session(_db()) as db:
        _game(db, 1)
        _row(db, 1, "A", "B", days_ago=10, observed_days_ago=-1,
             points=300, version="corrected-v2")
        db.flush()
        result = load_nba_team_efficiency(
            db, "test-provider", "A", CUTOFF, min_games=1
        )
        assert result is not None
        assert result.offensive_rating == pytest.approx(110 / (85 + .44 * 20 - 10 + 12) * 100)
        assert result.normalizer_versions == ("v1",)


def test_team_loader_reports_normalizer_versions_from_both_paired_rows():
    with Session(_db()) as db:
        _game(db, 702)
        # The opponent-side row carries a distinct normalizer version in
        # the same provider observation batch as the home-side row.
        _row(db, 702, "B", "A", days_ago=10, observed_days_ago=9,
             version="normalizer-v2")
        db.flush()

        result = load_nba_team_efficiency(
            db, "test-provider", "A", CUTOFF, min_games=1
        )
        assert result is not None
        assert result.normalizer_versions == ("normalizer-v2", "v1")


def test_loader_fails_closed_for_unpaired_or_malformed_games():
    with Session(_db()) as db:
        _row(db, 1, "A", "B")
        _row(db, 2, "A", "C")
        _row(db, 2, "C", "A", points=0)
        db.flush()
        assert load_nba_team_efficiency(
            db, "test-provider", "A", CUTOFF, min_games=1
        ) is None


@pytest.mark.parametrize("kwargs", [
    {"lookback_days": True}, {"lookback_days": 1.5},
    {"limit": False}, {"limit": 0}, {"min_games": True},
])
def test_loader_rejects_invalid_limits(kwargs):
    with Session(_db()) as db:
        args = dict(db=db, provider="test-provider", provider_team_id="A",
                    cutoff=CUTOFF)
        args.update(kwargs)
        with pytest.raises(ValueError):
            load_nba_team_efficiency(**args)


def test_loader_rejects_invalid_provider_identity_and_cutoff():
    with Session(_db()) as db:
        with pytest.raises(ValueError):
            load_nba_team_efficiency(db, "", "A", CUTOFF)
        with pytest.raises(ValueError):
            load_nba_team_efficiency(db, "test-provider", "", CUTOFF)
        with pytest.raises(ValueError, match="datetime"):
            load_nba_team_efficiency(db, "test-provider", "A", "2026-12-29")


def test_league_baseline_uses_only_paired_games_known_before_cutoff():
    with Session(_db()) as db:
        for index in range(30):
            _game(db, index + 100, days_ago=10 + index)
        _row(db, 999, "A", "B", days_ago=2, observed_days_ago=-1,
             points=500, version="late-correction")
        db.flush()
        baseline = load_nba_league_efficiency(
            db, "test-provider", CUTOFF, min_games=30
        )
        assert baseline is not None
        assert baseline.games == 30
        assert baseline.offensive_rating == pytest.approx(
            210 / (2 * (85 + .44 * 20 - 10 + 12)) * 100
        )
        assert baseline.pace == pytest.approx(85 + .44 * 20 - 10 + 12)
        assert set(baseline.game_ids) == {str(i) for i in range(100, 130)}
        assert baseline.normalizer_versions == ("v1",)


def test_league_baseline_returns_none_without_minimum_history():
    with Session(_db()) as db:
        for index in range(4):
            _game(db, index + 1, days_ago=10 + index)
        assert load_nba_league_efficiency(
            db, "test-provider", CUTOFF, min_games=5
        ) is None


def test_latest_observation_wins_when_provider_corrects_game_date_backwards():
    with Session(_db()) as db:
        # The first version has a later game_date but was observed earlier.
        _game(db, 700, days_ago=8)
        # The provider later corrects the game date backwards and updates both rows.
        _row(db, 700, "A", "B", days_ago=10, observed_days_ago=7,
             points=130, version="corrected-v2")
        _row(db, 700, "B", "A", days_ago=10, observed_days_ago=7,
             points=120, version="corrected-v2")
        db.flush()

        team = load_nba_team_efficiency(
            db, "test-provider", "A", CUTOFF, min_games=1
        )
        league = load_nba_league_efficiency(
            db, "test-provider", CUTOFF, min_games=1
        )
        possessions = 85 + .44 * 20 - 10 + 12
        assert team is not None
        assert team.offensive_rating == pytest.approx(130 / possessions * 100)
        assert team.normalizer_versions == ("corrected-v2",)
        assert league is not None
        assert league.offensive_rating == pytest.approx(250 / (2 * possessions) * 100)
        assert league.normalizer_versions == ("corrected-v2",)


def test_latest_correction_outside_lookback_does_not_resurrect_old_final_row():
    with Session(_db()) as db:
        _game(db, 701, days_ago=8)
        # Latest version moves the game beyond the as-of cutoff.
        _row(db, 701, "A", "B", days_ago=-1, observed_days_ago=7,
             points=130, version="corrected-v2")
        _row(db, 701, "B", "A", days_ago=-1, observed_days_ago=7,
             points=120, version="corrected-v2")
        db.flush()

        assert load_nba_team_efficiency(
            db, "test-provider", "A", CUTOFF, min_games=1
        ) is None
        assert load_nba_league_efficiency(
            db, "test-provider", CUTOFF, min_games=1
        ) is None



def test_loaders_reject_paired_rows_with_different_game_dates():
    with Session(_db()) as db:
        _game(db, 703, days_ago=10)
        rows = db.query(NBATeamGameObservation).filter(
            NBATeamGameObservation.provider_game_id == "703",
        ).all()
        rows[1].game_date = rows[1].game_date + dt.timedelta(minutes=1)
        db.flush()

        assert load_nba_team_efficiency(
            db, "test-provider", "A", CUTOFF, min_games=1,
        ) is None
        assert load_nba_league_efficiency(
            db, "test-provider", CUTOFF, min_games=1,
        ) is None
