"""PostgreSQL snapshot-isolation regression tests for the SOC evidence reader."""
import concurrent.futures
import datetime as dt
import threading
import uuid

import pytest
from sqlalchemy import event

from app.db import SessionLocal, engine
from app.engine.soccer_analysis_reader import read_soccer_analysis_evidence
from app.models import Match, ShadowPrediction, Team


if engine.dialect.name != "postgresql":
    pytest.skip("requires PostgreSQL DATABASE_URL", allow_module_level=True)


UTC = dt.timezone.utc


def test_reader_pins_repeatable_read_snapshot_across_concurrent_match_update():
    suffix = uuid.uuid4().hex[:16]
    fixture_id = int(uuid.uuid4().int % 1_000_000_000) + 1
    home_api_id = int(uuid.uuid4().int % 1_000_000_000) + 1
    away_api_id = home_api_id + 1
    league = ("T" + suffix)[:24]
    home = Team(sport="SOC", name=f"Reader Home {suffix}", short="RH", api_id=home_api_id)
    away = Team(sport="SOC", name=f"Reader Away {suffix}", short="RA", api_id=away_api_id)
    kickoff = dt.datetime(2027, 1, 2, 15, tzinfo=UTC)
    target = Match(
        sport="SOC", league=league, ext_id=f"af-{fixture_id}",
        fixture_id=fixture_id, home_id=0, away_id=0, kickoff=kickoff,
        status="scheduled",
    )
    entered_first_select = threading.Event()
    release_reader = threading.Event()
    reader_thread_id = {"value": None}
    statements = []

    with SessionLocal() as db:
        db.add_all([home, away])
        db.flush()
        target.home_id, target.away_id = home.id, away.id
        db.add(target)
        db.flush()
        shadow = ShadowPrediction(
            match_id=target.id, sport="SOC", league=league, market="1x2",
            engine_version="reader-postgres-isolation-test",
            feature_cutoff=dt.datetime(2026, 12, 1, 10, tzinfo=UTC),
            predicted_at=dt.datetime(2026, 12, 1, 11, tzinfo=UTC),
            prediction={"home_win": 0.4, "draw": 0.3, "away_win": 0.3},
            feature_snapshot={"league_fixture_ids": []},
            source_snapshot={"home_team_fixture_ids": [], "away_team_fixture_ids": []},
        )
        db.add(shadow)
        db.commit()
        shadow_id, match_id = shadow.id, target.id

    def observe_sql(_conn, _cursor, statement, _parameters, _context, _many):
        normalized = statement.strip().upper()
        statements.append(normalized)
        if threading.get_ident() == reader_thread_id["value"] and normalized.startswith("SELECT"):
            if not entered_first_select.is_set():
                entered_first_select.set()
                if not release_reader.wait(timeout=10):
                    raise TimeoutError("concurrent writer did not release SOC reader")

    event.listen(engine, "after_cursor_execute", observe_sql)
    try:
        def read():
            reader_thread_id["value"] = threading.get_ident()
            return read_soccer_analysis_evidence(
                SessionLocal, shadow_id,
                generated_at=dt.datetime(2026, 12, 1, 12, tzinfo=UTC),
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(read)
            assert entered_first_select.wait(timeout=10)
            with SessionLocal() as writer:
                current = writer.get(Match, match_id)
                current.ext_id = f"changed-{fixture_id}"
                writer.commit()
            release_reader.set()
            result = pending.result(timeout=10)

        assert any("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY" in sql
                   for sql in statements)
        assert result["match"]["identity_status"] == "verified"
    finally:
        release_reader.set()
        event.remove(engine, "after_cursor_execute", observe_sql)
        with SessionLocal() as db:
            record = db.get(ShadowPrediction, shadow_id)
            match = db.get(Match, match_id)
            if record is not None:
                db.delete(record)
                db.flush()
            if match is not None:
                db.delete(match)
                db.flush()
            for team_id in (home.id, away.id):
                team = db.get(Team, team_id)
                if team is not None:
                    db.delete(team)
            db.commit()
