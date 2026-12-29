import datetime as dt

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.soccer_walkforward import evaluate_soccer_walk_forward
from app.models import Match, Team, TeamStat


UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 20, 12, tzinfo=UTC)


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def _fixture(db, home, away, fixture_id, kickoff, *, home_xg=1.5, away_xg=1.0,
             status="final", home_score=2, away_score=1):
    match = Match(
        sport="SOC", league="epl", ext_id=f"af-{fixture_id}",
        fixture_id=fixture_id, home_id=home.id, away_id=away.id,
        kickoff=kickoff, status=status, home_score=home_score, away_score=away_score,
    )
    db.add(match)
    db.flush()
    for team, opponent, venue, xgf, xga in (
        (home, away, "H", home_xg, away_xg),
        (away, home, "A", away_xg, home_xg),
    ):
        db.add(TeamStat(
            team_id=team.id, fixture_id=fixture_id, date=kickoff,
            venue=venue, opponent=opponent.name,
            gf=2 if venue == "H" else 1,
            ga=1 if venue == "H" else 2,
            xg_for=xgf, xg_against=xga, source="api_football",
            updated_at=kickoff + dt.timedelta(hours=3),
        ))
    db.flush()
    return match


def test_walk_forward_scores_only_with_pre_kickoff_verified_data():
    with Session(_db()) as db:
        home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=1)
        away = Team(sport="SOC", name="Beta FC", short="Beta", api_id=2)
        db.add_all([home, away])
        db.flush()
        for index in range(35):
            played = CUTOFF - dt.timedelta(days=10 + index)
            _fixture(db, home, away, 1000 + index, played,
                     home_xg=1.6, away_xg=0.9)
        target = _fixture(db, home, away, 2000, CUTOFF,
                          home_xg=8.0, away_xg=0.1)
        db.flush()

        report = evaluate_soccer_walk_forward(
            db, "epl", CUTOFF, CUTOFF + dt.timedelta(days=1),
            min_league_fixtures=30, min_team_matches=5,
        )
        assert report.evaluated == 1
        assert report.skipped == 0
        assert report.data_sources == ("api_football",)
        assert report.availability_policy == "final_match_and_both_team_stats_date_and_updated_at_before_target_kickoff"
        assert report.fixtures[0].match_id == target.id
        assert report.fixtures[0].cutoff == CUTOFF
        assert report.fixtures[0].home_xg < 8.0
        assert report.fixtures[0].away_xg > 0.1
        assert 0 <= report.fixtures[0].p_home <= 1
        assert 0 <= report.mean_brier <= 2
        assert report.mean_log_loss >= 0


def test_walk_forward_skips_when_verified_history_is_insufficient():
    with Session(_db()) as db:
        home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=1)
        away = Team(sport="SOC", name="Beta FC", short="Beta", api_id=2)
        db.add_all([home, away])
        db.flush()
        target = _fixture(db, home, away, 3000, CUTOFF)
        report = evaluate_soccer_walk_forward(
            db, "epl", CUTOFF, CUTOFF + dt.timedelta(days=1),
            min_league_fixtures=30, min_team_matches=5,
        )
        assert report.evaluated == 0
        assert report.skipped == 1
        assert report.mean_brier is None
        assert report.mean_log_loss is None


def test_walk_forward_rejects_invalid_date_window_and_limits():
    with Session(_db()) as db:
        args = dict(db=db, league="epl", start=CUTOFF, end=CUTOFF)
        try:
            evaluate_soccer_walk_forward(**args)
            assert False, "expected invalid date range"
        except ValueError:
            pass
        try:
            evaluate_soccer_walk_forward(
                db, "epl", CUTOFF, CUTOFF + dt.timedelta(days=1),
                max_fixtures=True,
            )
            assert False, "expected invalid limit"
        except ValueError:
            pass


def test_walk_forward_excludes_duplicate_provider_fixture_targets():
    with Session(_db()) as db:
        home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=1)
        away = Team(sport="SOC", name="Beta FC", short="Beta", api_id=2)
        db.add_all([home, away])
        db.flush()
        original = _fixture(db, home, away, 4000, CUTOFF)
        duplicate = Match(
            sport="SOC", league="epl", ext_id="af-4000-duplicate",
            fixture_id=4000, home_id=home.id, away_id=away.id,
            kickoff=CUTOFF, status="final", home_score=1, away_score=0,
        )
        db.add(duplicate)
        db.flush()

        report = evaluate_soccer_walk_forward(
            db, "epl", CUTOFF, CUTOFF + dt.timedelta(days=1),
            min_league_fixtures=30, min_team_matches=5, max_fixtures=1,
        )

        assert report.evaluated == 0
        assert report.invalid_targets == 1
        assert report.skipped == 1
        assert report.fixtures == ()



def test_walk_forward_counts_missing_fixture_identity_and_incomplete_scores():
    with Session(_db()) as db:
        home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=1)
        away = Team(sport="SOC", name="Beta FC", short="Beta", api_id=2)
        db.add_all([home, away])
        db.flush()
        db.add_all([
            Match(
                sport="SOC", league="epl", ext_id="missing-fixture-id",
                fixture_id=None, home_id=home.id, away_id=away.id,
                kickoff=CUTOFF, status="final", home_score=1, away_score=0,
            ),
            Match(
                sport="SOC", league="epl", ext_id="missing-final-score",
                fixture_id=5001, home_id=home.id, away_id=away.id,
                kickoff=CUTOFF, status="final", home_score=None, away_score=0,
            ),
        ])
        db.flush()

        report = evaluate_soccer_walk_forward(
            db, "epl", CUTOFF, CUTOFF + dt.timedelta(days=1),
        )

        assert report.evaluated == 0
        assert report.invalid_targets == 2
        assert report.skipped == 2
        assert report.fixtures == ()



def test_walk_forward_counts_malformed_targets_beyond_max_fixtures():
    with Session(_db()) as db:
        home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=1)
        away = Team(sport="SOC", name="Beta FC", short="Beta", api_id=2)
        db.add_all([home, away])
        db.flush()
        # This valid target sorts first and fills the capped evaluation slice.
        _fixture(db, home, away, 6001, CUTOFF)
        # A malformed target outside that slice must still be in the denominator.
        db.add(Match(
            sport="SOC", league="epl", ext_id="negative-final-score",
            fixture_id=6002, home_id=home.id, away_id=away.id,
            kickoff=CUTOFF + dt.timedelta(minutes=1), status="final",
            home_score=-1, away_score=0,
        ))
        db.flush()

        report = evaluate_soccer_walk_forward(
            db, "epl", CUTOFF, CUTOFF + dt.timedelta(days=1),
            max_fixtures=1, min_league_fixtures=30, min_team_matches=5,
        )

        assert report.evaluated == 0
        assert report.invalid_targets == 1
        assert report.skipped == 2
        assert report.fixtures == ()



def test_walk_forward_counts_cross_sport_team_identity_as_invalid_target():
    with Session(_db()) as db:
        home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=1)
        away = Team(sport="NBA", name="Beta", short="Beta", api_id=2)
        db.add_all([home, away])
        db.flush()
        db.add(Match(
            sport="SOC", league="epl", ext_id="cross-sport-target",
            fixture_id=7001, home_id=home.id, away_id=away.id,
            kickoff=CUTOFF, status="final", home_score=2, away_score=1,
        ))
        db.flush()

        report = evaluate_soccer_walk_forward(
            db, "epl", CUTOFF, CUTOFF + dt.timedelta(days=1),
            max_fixtures=1,
        )

        assert report.evaluated == 0
        assert report.invalid_targets == 1
        assert report.skipped == 1
        assert report.fixtures == ()
