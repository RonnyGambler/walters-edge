import datetime as dt

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.shadow_collection import collect_soccer_shadow_predictions
from app.models import Match, ShadowPrediction, Team, TeamStat


UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


def _database():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def _seed_fixture(db, home, away, fixture_id, played_at):
    match = Match(
        sport="SOC", league="epl", ext_id=f"af-{fixture_id}",
        fixture_id=fixture_id, home_id=home.id, away_id=away.id,
        kickoff=played_at, status="final", home_score=2, away_score=1,
    )
    db.add(match)
    db.flush()
    updated = played_at + dt.timedelta(hours=3)
    db.add_all([
        TeamStat(
            team_id=home.id, fixture_id=fixture_id, date=played_at,
            venue="H", opponent=away.name, gf=2, ga=1,
            xg_for=1.5, xg_against=0.9, source="api_football",
            updated_at=updated,
        ),
        TeamStat(
            team_id=away.id, fixture_id=fixture_id, date=played_at,
            venue="A", opponent=home.name, gf=1, ga=2,
            xg_for=0.9, xg_against=1.5, source="api_football",
            updated_at=updated,
        ),
    ])


def _seed_database(db, history_count=30):
    home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=11)
    away = Team(sport="SOC", name="Beta FC", short="Beta", api_id=22)
    db.add_all([home, away])
    db.flush()
    for index in range(history_count):
        played = NOW - dt.timedelta(days=10 + index)
        _seed_fixture(db, home, away, 1000 + index, played)
    target = Match(
        sport="SOC", league="epl", ext_id="af-upcoming-1",
        fixture_id=99999, home_id=home.id, away_id=away.id,
        kickoff=NOW + dt.timedelta(hours=12), status="scheduled",
    )
    db.add(target)
    db.flush()
    return target


def test_soc_shadow_collection_records_traceable_pregame_forecast_once():
    with Session(_database()) as db:
        target = _seed_database(db)
        report = collect_soccer_shadow_predictions(
            db, now=NOW, window_hours=48, min_team_matches=5,
            min_league_fixtures=30,
        )
        rows = db.scalars(select(ShadowPrediction)).all()
        assert report.considered == 1
        assert report.recorded == 1
        assert report.insufficient_history == 0
        assert len(rows) == 1
        row = rows[0]
        assert row.match_id == target.id
        assert row.market == "1x2"
        assert row.sport == "SOC"
        # SQLite drops timezone metadata for DateTime(timezone=True); normalize
        # the round-tripped value before comparing it with the UTC input.
        assert row.predicted_at.replace(tzinfo=UTC) == NOW
        assert row.feature_cutoff.replace(tzinfo=UTC) == NOW
        assert row.predicted_at.replace(tzinfo=UTC) < target.kickoff
        assert row.feature_cutoff.replace(tzinfo=UTC) < target.kickoff
        assert row.engine_version == report.engine_version
        assert row.source_snapshot["provider"] == "api_football"
        assert len(row.source_snapshot["home_team_fixture_ids"]) == 20
        assert len(row.source_snapshot["away_team_fixture_ids"]) == 20
        assert len(row.source_snapshot["home_team_observations"]) == 20
        assert len(row.source_snapshot["away_team_observations"]) == 20
        assert set(row.feature_snapshot) >= {
            "league_fixture_ids", "league_fixtures", "league_xg",
            "league_home_xg", "league_away_xg", "league_home_multiplier",
        }
        assert abs(
            row.prediction["home_win"] + row.prediction["draw"]
            + row.prediction["away_win"] - 1.0
        ) < 1e-9

        retry = collect_soccer_shadow_predictions(
            db, now=NOW + dt.timedelta(minutes=30), window_hours=48,
            min_team_matches=5, min_league_fixtures=30,
        )
        assert retry.recorded == 0
        assert retry.already_recorded == 1
        assert db.scalar(select(ShadowPrediction.id).where(
            ShadowPrediction.match_id == target.id,
        )) == row.id


def test_soc_shadow_collection_fails_closed_when_team_history_is_insufficient():
    with Session(_database()) as db:
        _seed_database(db, history_count=4)
        report = collect_soccer_shadow_predictions(
            db, now=NOW, window_hours=48, min_team_matches=5,
            min_league_fixtures=1,
        )
        assert report.considered == 1
        assert report.recorded == 0
        assert report.insufficient_history == 1
        assert db.scalar(select(ShadowPrediction.id)) is None


def test_soc_shadow_collection_does_not_consider_live_or_out_of_window_matches():
    with Session(_database()) as db:
        target = _seed_database(db)
        target.status = "live"
        far = Match(
            sport="SOC", league="epl", ext_id="af-too-far",
            fixture_id=99998, home_id=target.home_id, away_id=target.away_id,
            kickoff=NOW + dt.timedelta(hours=72), status="scheduled",
        )
        db.add(far)
        db.flush()
        report = collect_soccer_shadow_predictions(db, now=NOW, window_hours=48)
        assert report.considered == 0
        assert report.recorded == 0
