import datetime as dt
import math
from types import SimpleNamespace

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.engine.soccer_analysis_reader import (
    _league_baseline_snapshot_matches,
    _snapshot_observations_match,
    read_soccer_analysis_evidence,
)
from app.models import Match, ShadowPrediction, Team


UTC = dt.timezone.utc


def _seeded_reader():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    session = factory()
    home = Team(sport="SOC", name="Home FC", short="Home", api_id=101)
    away = Team(sport="SOC", name="Away FC", short="Away", api_id=102)
    other = Team(sport="SOC", name="Other FC", short="Other", api_id=103)
    session.add_all([home, away, other])
    session.flush()

    target = Match(
        sport="SOC", league="EPL", ext_id="af-900", fixture_id=900,
        home_id=home.id, away_id=away.id,
        kickoff=dt.datetime(2027, 1, 2, 15, tzinfo=UTC),
        status="scheduled",
    )
    historical = [
        Match(
            sport="SOC", league="EPL", ext_id=f"af-{fixture_id}",
            fixture_id=fixture_id, home_id=home.id, away_id=other.id,
            kickoff=dt.datetime(2026, 11, fixture_id, 15, tzinfo=UTC),
            status="final", home_score=1, away_score=0,
        )
        for fixture_id in (1, 2, 3)
    ]
    session.add_all([target, *historical])
    session.flush()
    shadow = ShadowPrediction(
        match_id=target.id,
        sport="SOC",
        league="EPL",
        market="1x2",
        engine_version="test-reader-v1",
        feature_cutoff=dt.datetime(2026, 12, 1, 10, tzinfo=UTC),
        predicted_at=dt.datetime(2026, 12, 1, 11, tzinfo=UTC),
        prediction={"home_win": 0.4, "draw": 0.3, "away_win": 0.3},
        feature_snapshot={"league_fixture_ids": [3]},
        source_snapshot={
            "home_team_fixture_ids": [1],
            "away_team_fixture_ids": [2],
        },
    )
    session.add(shadow)
    session.commit()
    shadow_id = shadow.id
    session.close()
    return engine, factory, shadow_id


def test_reader_begins_sqlite_transaction_before_first_select_and_missing_stats_stay_unknown():
    engine, factory, shadow_id = _seeded_reader()
    statements = []

    def record_statement(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement.strip())

    event.listen(engine, "before_cursor_execute", record_statement)
    try:
        result = read_soccer_analysis_evidence(
            factory,
            shadow_id,
            generated_at=dt.datetime(2026, 12, 1, 12, tzinfo=UTC),
            min_team_matches=1,
            min_league_fixtures=1,
        )
        assert result["shadow"]["id"] == shadow_id
        assert result["match"]["identity_status"] == "verified"
        assert result["coverage"]["overall_status"] == "unknown"
        assert all(domain["status"] == "unknown" for domain in result["coverage"]["domains"])
        assert statements
        assert statements[0].upper() == "BEGIN"
        assert all(statement.upper().startswith("SELECT") or statement.upper() == "BEGIN"
                   for statement in statements)
    finally:
        event.remove(engine, "before_cursor_execute", record_statement)
        engine.dispose()


def test_reader_rejects_non_positive_shadow_id_without_opening_database():
    def forbidden_factory():
        raise AssertionError("session must not be opened for invalid input")

    try:
        read_soccer_analysis_evidence(
            forbidden_factory,
            0,
            generated_at=dt.datetime(2026, 12, 1, 12, tzinfo=UTC),
        )
    except ValueError as exc:
        assert "positive integer" in str(exc)
    else:
        raise AssertionError("expected invalid shadow ID to be rejected")


def test_reader_detects_fixture_id_collision_across_local_sports():
    engine, factory, shadow_id = _seeded_reader()
    session = factory()
    try:
        target = session.scalar(
            select(Match).where(Match.fixture_id == 900)
        )
        session.add(Match(
            sport="NBA",
            league="NBA",
            ext_id="nba-900",
            fixture_id=900,
            home_id=target.home_id,
            away_id=target.away_id,
            kickoff=target.kickoff,
            status="scheduled",
        ))
        session.commit()
        result = read_soccer_analysis_evidence(
            factory,
            shadow_id,
            generated_at=dt.datetime(2026, 12, 1, 12, tzinfo=UTC),
            min_team_matches=1,
            min_league_fixtures=1,
        )
        assert result["match"]["identity_status"] == "conflict"
    finally:
        session.close()
        engine.dispose()


def test_league_baseline_snapshot_is_reproduced_from_exact_paired_rows():
    matches = {
        1: [SimpleNamespace(home_id=11, away_id=22)],
        2: [SimpleNamespace(home_id=11, away_id=22)],
    }
    rows = {
        1: [SimpleNamespace(team_id=11, xg_for=1.5), SimpleNamespace(team_id=22, xg_for=0.5)],
        2: [SimpleNamespace(team_id=11, xg_for=2.5), SimpleNamespace(team_id=22, xg_for=1.5)],
    }
    expected_multiplier = math.exp((2 / 32) * math.log(2.0))
    feature = {
        "league_fixtures": 2,
        "league_xg": 1.5,
        "league_home_xg": 2.0,
        "league_away_xg": 1.0,
        "league_home_multiplier": expected_multiplier,
    }
    assert _league_baseline_snapshot_matches(feature, [1, 2], matches, rows)


def test_league_baseline_snapshot_mismatch_stays_unverified():
    matches = {
        1: [SimpleNamespace(home_id=11, away_id=22)],
        2: [SimpleNamespace(home_id=11, away_id=22)],
    }
    rows = {
        1: [SimpleNamespace(team_id=11, xg_for=1.5), SimpleNamespace(team_id=22, xg_for=0.5)],
        2: [SimpleNamespace(team_id=11, xg_for=2.5), SimpleNamespace(team_id=22, xg_for=1.5)],
    }
    feature = {
        "league_fixtures": 2,
        "league_xg": 1.75,
        "home_multiplier": math.exp((2 / 32) * math.log(2.0)),
    }
    assert not _league_baseline_snapshot_matches(feature, [1, 2], matches, rows)


def test_team_observations_must_match_exact_frozen_fixture_id_set():
    matches = {
        1: [SimpleNamespace(kickoff=dt.datetime(2026, 11, 1, tzinfo=UTC))],
        2: [SimpleNamespace(kickoff=dt.datetime(2026, 11, 2, tzinfo=UTC))],
    }
    rows = {
        1: [SimpleNamespace(team_id=11, date=dt.datetime(2026, 11, 1, tzinfo=UTC),
                            xg_for=1.2, xg_against=0.8)],
        2: [SimpleNamespace(team_id=11, date=dt.datetime(2026, 11, 2, tzinfo=UTC),
                            xg_for=1.4, xg_against=0.6)],
    }
    snapshot = {
        "home_team_observations": [
            {"fixture_id": 1, "played_at": "2026-11-01T00:00:00+00:00",
             "xg_for": 1.2, "xg_against": 0.8},
            {"fixture_id": 2, "played_at": "2026-11-02T00:00:00+00:00",
             "xg_for": 1.4, "xg_against": 0.6},
        ]
    }
    assert _snapshot_observations_match(
        snapshot, "home_team_observations", rows, matches, 11, [1, 2]
    )
    assert not _snapshot_observations_match(
        snapshot, "home_team_observations", rows, matches, 11, [1]
    )
