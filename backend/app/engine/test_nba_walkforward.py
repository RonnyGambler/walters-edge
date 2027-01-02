import datetime as dt

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.nba_walkforward import evaluate_nba_walk_forward
from app.models import NBATeamGameObservation


UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 29, 12, tzinfo=UTC)


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def _row(db, game_id, team, opponent, *, game_date, observed_at,
         points=110, status="final"):
    db.add(NBATeamGameObservation(
        provider="test-provider", provider_game_id=str(game_id),
        provider_team_id=team, opponent_provider_team_id=opponent,
        game_date=game_date, observed_at=observed_at, status=status,
        points=points, field_goals_attempted=85, free_throws_attempted=20,
        offensive_rebounds=10, turnovers=12, normalizer_version="v1",
    ))


def _game(db, game_id, date, *, observed_at=None, first_points=110, second_points=100):
    observed = observed_at or date + dt.timedelta(hours=2)
    _row(db, game_id, "A", "B", game_date=date, observed_at=observed, points=first_points)
    _row(db, game_id, "B", "A", game_date=date, observed_at=observed, points=second_points)


def test_walk_forward_predicts_using_only_games_before_tipoff():
    with Session(_db()) as db:
        for index in range(35):
            date = CUTOFF - dt.timedelta(days=10 + index)
            _game(db, index + 1, date)
        # Target labels are observed after tipoff, as expected for settled outcomes.
        _game(db, 999, CUTOFF, first_points=115, second_points=105)
        report = evaluate_nba_walk_forward(
            db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
            min_team_games=5, min_league_games=30,
        )
        assert report.evaluated == 1
        assert report.skipped == 0
        assert report.start == CUTOFF
        assert report.end == CUTOFF + dt.timedelta(days=1)
        game = report.games[0]
        assert game.provider_game_id == "999"
        assert game.cutoff == CUTOFF
        assert game.predicted_first_points > 0
        assert game.predicted_second_points > 0
        assert report.mean_absolute_error >= 0
        assert report.root_mean_squared_error >= 0
        assert report.normalizer_versions == ("v1",)
        assert report.invalid_targets == 0


def test_walk_forward_skips_without_sufficient_pregame_history():
    with Session(_db()) as db:
        _game(db, 999, CUTOFF)
        report = evaluate_nba_walk_forward(
            db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
            min_team_games=5, min_league_games=30,
        )
        assert report.evaluated == 0
        assert report.skipped == 1
        assert report.mean_absolute_error is None
        assert report.root_mean_squared_error is None


def test_walk_forward_rejects_invalid_window_and_limits():
    with Session(_db()) as db:
        try:
            evaluate_nba_walk_forward(db, "test-provider", CUTOFF, CUTOFF)
            assert False, "expected invalid date range"
        except ValueError:
            pass
        try:
            evaluate_nba_walk_forward(
                db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
                max_games=True,
            )
            assert False, "expected invalid limit"
        except ValueError:
            pass


def test_walk_forward_counts_malformed_target_pairs_as_skipped():
    with Session(_db()) as db:
        _row(
            db, 777, "A", "B", game_date=CUTOFF,
            observed_at=CUTOFF + dt.timedelta(hours=2), points=110,
        )
        report = evaluate_nba_walk_forward(
            db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
        )
        assert report.evaluated == 0
        assert report.skipped == 1
        assert report.invalid_targets == 1
        assert report.normalizer_versions == ()


def test_walk_forward_uses_latest_observation_when_game_date_is_corrected():
    with Session(_db()) as db:
        for index in range(35):
            date = CUTOFF - dt.timedelta(days=10 + index)
            _game(db, index + 1, date)
        original_date = CUTOFF + dt.timedelta(hours=8)
        corrected_date = CUTOFF + dt.timedelta(hours=6)
        original_observed = CUTOFF + dt.timedelta(hours=10)
        corrected_observed = CUTOFF + dt.timedelta(hours=12)
        _game(db, 888, original_date, observed_at=original_observed,
              first_points=115, second_points=105)
        _game(db, 888, corrected_date, observed_at=corrected_observed,
              first_points=125, second_points=95)
        report = evaluate_nba_walk_forward(
            db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
            min_team_games=5, min_league_games=30,
        )
        assert report.evaluated == 1
        assert report.invalid_targets == 0
        assert report.games[0].cutoff == corrected_date
        assert report.games[0].actual_first_points == 125
        assert report.games[0].actual_second_points == 95


def test_walk_forward_does_not_resurrect_target_moved_outside_window():
    with Session(_db()) as db:
        for index in range(35):
            date = CUTOFF - dt.timedelta(days=10 + index)
            _game(db, index + 1, date)
        _game(db, 889, CUTOFF + dt.timedelta(hours=8),
              observed_at=CUTOFF + dt.timedelta(hours=10),
              first_points=115, second_points=105)
        _game(db, 889, CUTOFF + dt.timedelta(days=2),
              observed_at=CUTOFF + dt.timedelta(hours=12),
              first_points=125, second_points=95)
        report = evaluate_nba_walk_forward(
            db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
            min_team_games=5, min_league_games=30,
        )
        assert report.evaluated == 0
        assert report.games == ()
        assert report.invalid_targets == 0



def test_walk_forward_counts_target_pair_with_inconsistent_game_dates_as_invalid():
    with Session(_db()) as db:
        first_date = CUTOFF
        second_date = CUTOFF + dt.timedelta(minutes=1)
        _row(
            db, 990, "A", "B", game_date=first_date,
            observed_at=CUTOFF + dt.timedelta(hours=2), points=110,
        )
        _row(
            db, 990, "B", "A", game_date=second_date,
            observed_at=CUTOFF + dt.timedelta(hours=2), points=100,
        )
        report = evaluate_nba_walk_forward(
            db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
            max_games=1,
        )
        assert report.evaluated == 0
        assert report.invalid_targets == 1
        assert report.skipped == 1
        assert report.games == ()



def test_walk_forward_rejects_target_pairs_with_mixed_observation_timestamps():
    with Session(_db()) as db:
        _row(
            db, 991, "A", "B", game_date=CUTOFF,
            observed_at=CUTOFF + dt.timedelta(hours=2), points=110,
        )
        _row(
            db, 991, "B", "A", game_date=CUTOFF,
            observed_at=CUTOFF + dt.timedelta(hours=3), points=100,
        )
        report = evaluate_nba_walk_forward(
            db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
        )
        assert report.evaluated == 0
        assert report.invalid_targets == 1
        assert report.skipped == 1


def test_walk_forward_rejects_target_pairs_with_mixed_normalizer_versions():
    with Session(_db()) as db:
        _game(db, 992, CUTOFF)
        row = db.query(NBATeamGameObservation).filter(
            NBATeamGameObservation.provider_game_id == "992",
            NBATeamGameObservation.provider_team_id == "B",
        ).one()
        row.normalizer_version = "v2"
        db.flush()
        report = evaluate_nba_walk_forward(
            db, "test-provider", CUTOFF, CUTOFF + dt.timedelta(days=1),
        )
        assert report.evaluated == 0
        assert report.invalid_targets == 1
        assert report.skipped == 1
