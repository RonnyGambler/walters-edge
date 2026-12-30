import datetime as dt

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
import pytest

from app.db import Base
from app.engine.soccer_xg_data import load_verified_team_xg, load_verified_league_xg
from app.models import Match, Team, TeamStat


UTC = dt.timezone.utc
TARGET = dt.datetime(2026, 12, 28, 12, tzinfo=UTC)


def _database():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def _teams(db):
    home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=11)
    away = Team(sport="SOC", name="Beta FC", short="Beta", api_id=22)
    db.add_all([home, away])
    db.flush()
    return home, away


def _fixture(db, home, away, fixture_id, *, days_ago=10, home_venue="H",
             home_opponent="Beta FC", away_venue="A", away_opponent="Alpha FC",
             home_xg=1.4, away_xg=1.0, source="api_football", counterpart=True,
             updated_at=None):
    played = TARGET - dt.timedelta(days=days_ago)
    updated_at = updated_at or (played + dt.timedelta(hours=3))
    match = Match(sport="SOC", league="epl", ext_id=f"af-{fixture_id}", fixture_id=fixture_id,
                  home_id=home.id, away_id=away.id, kickoff=played, status="final",
                  home_score=2, away_score=1)
    db.add(match)
    db.flush()
    db.add(TeamStat(team_id=home.id, fixture_id=fixture_id, date=played, venue=home_venue,
                    opponent=home_opponent, gf=2, ga=1, xg_for=home_xg, xg_against=1.0,
                    source=source, updated_at=updated_at))
    if counterpart:
        db.add(TeamStat(team_id=away.id, fixture_id=fixture_id, date=played, venue=away_venue,
                        opponent=away_opponent, gf=1, ga=2, xg_for=away_xg, xg_against=1.4,
                        source=source, updated_at=updated_at))
    db.flush()


def test_loader_returns_only_paired_verified_final_fixtures():
    with Session(_database()) as db:
        home, away = _teams(db)
        for i in range(5):
            _fixture(db, home, away, 100 + i, days_ago=10 + i)
        # Wrong opponent must not increase the valid sample.
        _fixture(db, home, away, 200, days_ago=20, home_opponent="Wrong FC")
        rows = load_verified_team_xg(db, home.id, TARGET)
        assert len(rows) == 5
        assert all(row.played_at < TARGET for row in rows)
        assert {row.fixture_id for row in rows} == set(range(100, 105))


def test_loader_rejects_missing_counterpart_wrong_venue_and_bad_source():
    with Session(_database()) as db:
        home, away = _teams(db)
        _fixture(db, home, away, 301, counterpart=False)
        _fixture(db, home, away, 302, home_venue="A")
        _fixture(db, home, away, 303, source="manual_unverified")
        assert load_verified_team_xg(db, home.id, TARGET) == []


def test_loader_rejects_future_matches_and_invalid_xg():
    with Session(_database()) as db:
        home, away = _teams(db)
        _fixture(db, home, away, 401, days_ago=-1)
        _fixture(db, home, away, 402, home_xg=float("nan"))
        assert load_verified_team_xg(db, home.id, TARGET) == []



def test_league_baseline_uses_only_verified_pre_kickoff_fixtures():
    with Session(_database()) as db:
        home, away = _teams(db)
        for i in range(30):
            _fixture(db, home, away, 500 + i, days_ago=10 + i, home_xg=1.5, away_xg=0.9)
        _fixture(db, home, away, 900, days_ago=-1, home_xg=4.0, away_xg=0.2)
        baseline = load_verified_league_xg(db, "epl", TARGET, min_fixtures=30)
        assert baseline is not None
        assert baseline.fixtures == 30
        assert baseline.home_xg == 1.5
        assert baseline.away_xg == 0.9
        assert baseline.league_xg == 1.2
        assert round(baseline.home_multiplier, 6) == round((1.5 / 0.9) ** 0.5, 6)
        assert baseline.as_of == TARGET
        assert set(baseline.fixture_ids) == set(range(500, 530))
        assert len(baseline.fixture_ids) == baseline.fixtures


def test_league_baseline_fails_closed_on_small_or_wrong_league_sample():
    with Session(_database()) as db:
        home, away = _teams(db)
        for i in range(29):
            _fixture(db, home, away, 1000 + i, days_ago=10 + i)
        assert load_verified_league_xg(db, "epl", TARGET, min_fixtures=30) is None
        assert load_verified_league_xg(db, "la_liga", TARGET, min_fixtures=1) is None


@pytest.mark.parametrize("kwargs", [
    {"lookback_days": True}, {"lookback_days": 1.5},
    {"limit": False}, {"limit": 0}, {"team_id": True},
])
def test_team_loader_rejects_invalid_query_limits(kwargs):
    with Session(_database()) as db:
        home, _ = _teams(db)
        args = {"team_id": home.id, "kickoff": TARGET}
        args.update(kwargs)
        with pytest.raises(ValueError):
            load_verified_team_xg(db, **args)


@pytest.mark.parametrize("kwargs", [
    {"min_fixtures": True}, {"min_fixtures": 1.5},
    {"lookback_days": False}, {"lookback_days": 0},
    {"league": ""},
])
def test_league_loader_rejects_invalid_configuration(kwargs):
    with Session(_database()) as db:
        args = {"db": db, "league": "epl", "kickoff": TARGET}
        args.update(kwargs)
        with pytest.raises(ValueError):
            load_verified_league_xg(**args)


def test_loaders_reject_non_datetime_cutoff():
    with Session(_database()) as db:
        home, _ = _teams(db)
        with pytest.raises(ValueError, match="datetime"):
            load_verified_team_xg(db, home.id, "2026-12-28")
        with pytest.raises(ValueError, match="datetime"):
            load_verified_league_xg(db, "epl", "2026-12-28")



def test_team_loader_excludes_late_stat_corrections_after_as_of_cutoff():
    with Session(_database()) as db:
        home, away = _teams(db)
        _fixture(
            db, home, away, 1701, days_ago=10,
            updated_at=TARGET + dt.timedelta(minutes=1),
        )
        assert load_verified_team_xg(db, home.id, TARGET) == []


def test_league_baseline_excludes_late_stat_corrections_after_as_of_cutoff():
    with Session(_database()) as db:
        home, away = _teams(db)
        for i in range(30):
            _fixture(
                db, home, away, 1800 + i, days_ago=10 + i,
                updated_at=TARGET + dt.timedelta(minutes=1),
            )
        assert load_verified_league_xg(db, "epl", TARGET, min_fixtures=1) is None


def test_team_loader_excludes_late_counterpart_correction_after_as_of_cutoff():
    with Session(_database()) as db:
        home, away = _teams(db)
        played = TARGET - dt.timedelta(days=10)
        match = Match(sport="SOC", league="epl", ext_id="af-1702", fixture_id=1702,
                      home_id=home.id, away_id=away.id, kickoff=played, status="final",
                      home_score=2, away_score=1)
        db.add(match)
        db.flush()
        db.add_all([
            TeamStat(team_id=home.id, fixture_id=1702, date=played, venue="H",
                     opponent="Beta FC", gf=2, ga=1, xg_for=1.4, xg_against=1.0,
                     source="api_football", updated_at=played + dt.timedelta(hours=3)),
            TeamStat(team_id=away.id, fixture_id=1702, date=played, venue="A",
                     opponent="Alpha FC", gf=1, ga=2, xg_for=1.0, xg_against=1.4,
                     source="api_football", updated_at=TARGET + dt.timedelta(minutes=1)),
        ])
        db.flush()
        assert load_verified_team_xg(db, home.id, TARGET) == []


def test_team_loader_excludes_counterpart_stat_dated_after_as_of_cutoff():
    with Session(_database()) as db:
        home, away = _teams(db)
        played = TARGET - dt.timedelta(hours=12)
        match = Match(sport="SOC", league="epl", ext_id="af-1703", fixture_id=1703,
                      home_id=home.id, away_id=away.id, kickoff=played, status="final",
                      home_score=2, away_score=1)
        db.add(match)
        db.flush()
        db.add_all([
            TeamStat(team_id=home.id, fixture_id=1703, date=played, venue="H",
                     opponent="Beta FC", gf=2, ga=1, xg_for=1.4, xg_against=1.0,
                     source="api_football", updated_at=played + dt.timedelta(minutes=10)),
            TeamStat(team_id=away.id, fixture_id=1703, date=TARGET + dt.timedelta(minutes=5), venue="A",
                     opponent="Alpha FC", gf=1, ga=2, xg_for=1.0, xg_against=1.4,
                     source="api_football", updated_at=TARGET - dt.timedelta(minutes=1)),
        ])
        db.flush()
        assert load_verified_team_xg(db, home.id, TARGET) == []




@pytest.mark.parametrize("missing_field", ["date", "updated_at"])
def test_team_loader_excludes_counterpart_with_missing_temporal_provenance(missing_field):
    with Session(_database()) as db:
        home, away = _teams(db)
        played = TARGET - dt.timedelta(days=10)
        db.add(Match(sport="SOC", league="epl", ext_id="af-1704", fixture_id=1704,
                     home_id=home.id, away_id=away.id, kickoff=played, status="final",
                     home_score=2, away_score=1))
        db.flush()
        counterpart_values = {
            "team_id": away.id, "fixture_id": 1704, "date": played, "venue": "A",
            "opponent": "Alpha FC", "gf": 1, "ga": 2, "xg_for": 1.0,
            "xg_against": 1.4, "source": "api_football",
            "updated_at": played + dt.timedelta(hours=3),
        }
        counterpart_values[missing_field] = None
        db.add_all([
            TeamStat(team_id=home.id, fixture_id=1704, date=played, venue="H",
                     opponent="Beta FC", gf=2, ga=1, xg_for=1.4, xg_against=1.0,
                     source="api_football", updated_at=played + dt.timedelta(hours=3)),
            TeamStat(**counterpart_values),
        ])
        db.flush()
        assert load_verified_team_xg(db, home.id, TARGET) == []


def test_team_loader_rejects_cross_sport_opponent_identity():
    with Session(_database()) as db:
        home = Team(sport="SOC", name="Alpha FC", short="Alpha", api_id=11)
        away = Team(sport="NBA", name="Beta FC", short="Beta", api_id=22)
        db.add_all([home, away])
        db.flush()
        played = TARGET - dt.timedelta(days=10)
        db.add(Match(
            sport="SOC", league="epl", ext_id="af-cross-sport", fixture_id=1901,
            home_id=home.id, away_id=away.id, kickoff=played, status="final",
            home_score=2, away_score=1,
        ))
        db.flush()
        db.add_all([
            TeamStat(team_id=home.id, fixture_id=1901, date=played, venue="H",
                     opponent="Beta FC", gf=2, ga=1, xg_for=1.4, xg_against=1.0,
                     source="api_football", updated_at=played + dt.timedelta(hours=3)),
            TeamStat(team_id=away.id, fixture_id=1901, date=played, venue="A",
                     opponent="Alpha FC", gf=1, ga=2, xg_for=1.0, xg_against=1.4,
                     source="api_football", updated_at=played + dt.timedelta(hours=3)),
        ])
        db.flush()

        assert load_verified_team_xg(db, home.id, TARGET) == []
        assert load_verified_league_xg(db, "epl", TARGET, min_fixtures=1) is None



def test_loaders_reject_paired_team_stats_that_conflict_with_final_score():
    with Session(_database()) as db:
        home, away = _teams(db)
        _fixture(db, home, away, 1951)
        # Provider xG rows claim a different score than the canonical fixture.
        home_stat = db.scalar(select(TeamStat).where(
            TeamStat.fixture_id == 1951, TeamStat.team_id == home.id,
        ))
        home_stat.gf = 9
        db.flush()

        assert load_verified_team_xg(db, home.id, TARGET) == []
        assert load_verified_league_xg(db, "epl", TARGET, min_fixtures=1) is None


def test_loaders_reject_noncanonical_provider_fixture_crosswalk():
    with Session(_database()) as db:
        home, away = _teams(db)
        _fixture(db, home, away, 2051)
        match = db.scalar(select(Match).where(Match.fixture_id == 2051))
        match.ext_id = "legacy-2051"
        db.flush()

        assert load_verified_team_xg(db, home.id, TARGET) == []
        assert load_verified_league_xg(db, "epl", TARGET, min_fixtures=1) is None
