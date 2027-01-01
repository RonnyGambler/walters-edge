import datetime as dt

import pytest

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.historical_backfill import (
    reconcile_fixture_backfill, restart_fixture_reconciliation, sync_next_fixture_page,
)
from app.models import HistoricalSyncState, Match


UTC = dt.timezone.utc
START = dt.date(2025, 8, 1)
END = dt.date(2026, 5, 31)


def _fixture(fid, *, status="FT", home_goals=2, away_goals=1):
    return {
        "fixture_id": fid,
        "date": dt.datetime(2025, 8, fid, 15, tzinfo=UTC),
        "status": status,
        "home": f"Home {fid}",
        "home_api_id": 1000 + fid,
        "away": f"Away {fid}",
        "away_api_id": 2000 + fid,
        "home_goals": home_goals,
        "away_goals": away_goals,
    }


class FakeApi:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def iter_fixture_pages(self, league, start_date, end_date, *, season, start_page, expected_total_pages):
        self.calls.append((start_page, expected_total_pages))
        total = len(self.pages)
        assert expected_total_pages in (None, total)
        for page in range(start_page, total + 1):
            yield page, total, self.pages[page - 1]


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_backfill_saves_each_page_and_cursor_in_same_transaction():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(2)]])
    with Session(engine) as db:
        first = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert first["status"] == "partial"
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.cursor == "page:2;total:2"
        assert state.provider_record_ids == ["1"]
        assert db.scalar(select(Match).where(Match.fixture_id == 1)) is not None

        second = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert second["status"] == "awaiting_reconciliation"
        db.commit()
        assert api.calls == [(1, None), (2, 2)]
        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result == {"status": "complete", "complete": True, "fetched": 2, "stored": 2}
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.status == "complete"
        assert state.cursor == "complete:2"
        assert state.provider_record_ids == ["1", "2"]
    engine.dispose()


def test_backfill_rollback_retries_same_page_without_duplicate_rows():
    engine = _db()
    api = FakeApi([[_fixture(1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.rollback()
        assert db.scalar(select(Match)) is None
        retry = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert retry["page"] == 1
        db.commit()
        assert len(db.scalars(select(Match)).all()) == 1
    engine.dispose()


@pytest.mark.parametrize(
    "home_goals,away_goals",
    [
        (None, 1),
        (1, None),
        (-1, 0),
        (0, -1),
        (True, 0),
        (0, False),
        ("2", 1),
    ],
)
def test_final_fixture_rejects_invalid_or_incomplete_goal_totals(home_goals, away_goals):
    import pytest
    from app.engine.historical_backfill import _upsert_fixture

    engine = _db()
    with Session(engine) as db:
        with pytest.raises(ValueError, match="invalid or incomplete goal totals"):
            _upsert_fixture(
                db, "epl", _fixture(1, home_goals=home_goals, away_goals=away_goals)
            )
        db.rollback()
        assert db.scalar(select(Match)) is None
    engine.dispose()


def test_incomplete_provider_response_does_not_erase_final_score():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(1, status="NS", home_goals=None, away_goals=None)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        assert (match.status, match.home_score, match.away_score) == ("final", 2, 1)
        # A new sync scope is not simulated here: directly test the normalizer on the same fixture.
        from app.engine.historical_backfill import _upsert_fixture
        outcome = _upsert_fixture(db, "epl", _fixture(1, status="NS", home_goals=None, away_goals=None))
        assert outcome in {"updated", "skipped"}
        assert (match.status, match.home_score, match.away_score) == ("final", 2, 1)
    engine.dispose()


def test_reconciliation_refuses_missing_stored_fixture():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(2)]])
    with Session(engine) as db:
        sync_next_fixture_page(db, league="epl", start_date=START, end_date=END, season=2025, api=api)
        db.commit()
        sync_next_fixture_page(db, league="epl", start_date=START, end_date=END, season=2025, api=api)
        db.commit()
        # Simulate an incomplete local write without changing the pinned provider window.
        db.execute(delete(Match).where(Match.fixture_id == 2))
        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result["complete"] is False
        assert result["status"] == "partial"
    engine.dispose()


def test_new_date_window_gets_independent_cursor_without_mutating_existing_window():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(2)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        first_state = db.scalar(select(HistoricalSyncState))
        first_cursor = first_state.cursor
        result = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=dt.date(2026, 5, 30),
            season=2025, api=api,
        )
        assert result["page"] == 1
        db.commit()
        states = db.scalars(select(HistoricalSyncState).order_by(HistoricalSyncState.id)).all()
        assert len(states) == 2
        assert states[0].cursor == first_cursor
        assert states[1].cursor == "page:2;total:2"
    engine.dispose()


def test_empty_provider_history_cannot_be_marked_complete():
    engine = _db()
    api = FakeApi([[]])
    with Session(engine) as db:
        result = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert result["status"] == "awaiting_reconciliation"
        db.commit()
        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result == {"status": "partial", "complete": False, "fetched": 0, "stored": 0}
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.status == "partial"
        assert state.last_success_at is None
    engine.dispose()


def test_reconciliation_rejects_changed_date_window():
    engine = _db()
    api = FakeApi([[_fixture(1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        try:
            reconcile_fixture_backfill(
                db, league="epl", start_date=START, end_date=dt.date(2026, 5, 30),
                season=2025,
            )
        except ValueError as exc:
            assert "fixture pages have not all been processed" in str(exc)
        else:
            raise AssertionError("reconciliation with a different date window must fail")
    engine.dispose()



def test_team_name_match_with_conflicting_provider_id_is_rejected():
    import pytest
    from app.engine.historical_backfill import _team
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        existing = Team(sport="SOC", name="Arsenal", short="ARS", api_id=42)
        db.add(existing)
        db.commit()

        with pytest.raises(ValueError, match="team identity conflict"):
            _team(db, "Arsenal", 99)

        assert db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == 42)).id == existing.id
        assert db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == 99)) is None
    engine.dispose()


def test_verified_score_correction_is_audited_once():
    from app.engine.historical_backfill import _upsert_fixture
    from app.models import HistoricalCorrection

    engine = _db()
    with Session(engine) as db:
        _upsert_fixture(db, "epl", _fixture(1, home_goals=2, away_goals=1))
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        assert (match.status, match.home_score, match.away_score) == ("final", 2, 1)

        outcome = _upsert_fixture(
            db, "epl", _fixture(1, home_goals=3, away_goals=1)
        )
        assert outcome == "updated"
        db.commit()
        audits = db.scalars(select(HistoricalCorrection)).all()
        assert len(audits) == 1
        assert audits[0].match_id == match.id
        assert audits[0].provider == "api_football"
        assert audits[0].provider_fixture_id == "1"
        assert audits[0].field_name == "final_score"
        assert audits[0].previous_value == {"home_score": 2, "away_score": 1}
        assert audits[0].corrected_value == {"home_score": 3, "away_score": 1}

        # Reprocessing the same corrected provider record must not create another event.
        _upsert_fixture(db, "epl", _fixture(1, home_goals=3, away_goals=1))
        db.commit()
        assert len(db.scalars(select(HistoricalCorrection)).all()) == 1
        assert (match.home_score, match.away_score) == (3, 1)
    engine.dispose()


def test_completed_window_can_be_reopened_for_bounded_score_corrections():
    from app.models import HistoricalCorrection

    engine = _db()
    api = FakeApi([[_fixture(1, home_goals=2, away_goals=1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        db.commit()

        reopened = restart_fixture_reconciliation(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert reopened == {"status": "reopened", "cursor": "page:1", "provider_calls": 0}
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.provider_record_ids == []

        correction_api = FakeApi([[_fixture(1, home_goals=3, away_goals=1)]])
        page = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025,
            api=correction_api,
        )
        assert page["updated"] == 1
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        assert (match.home_score, match.away_score) == (3, 1)
        audits = db.scalars(select(HistoricalCorrection)).all()
        assert len(audits) == 1
        assert audits[0].previous_value == {"home_score": 2, "away_score": 1}
        assert audits[0].corrected_value == {"home_score": 3, "away_score": 1}

        completed = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert completed["complete"] is True
        assert completed["fetched"] == completed["stored"] == 1
        db.commit()
    engine.dispose()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"start_date": dt.datetime(2025, 8, 1, tzinfo=UTC)}, "calendar dates"),
        ({"end_date": dt.datetime(2026, 5, 31, tzinfo=UTC)}, "calendar dates"),
        ({"season": True}, "valid start year"),
        ({"season": 2025.0}, "valid start year"),
        ({"league": ""}, "non-empty identifier"),
        ({"league": "x" * 65}, "non-empty identifier"),
    ],
)
def test_reconciliation_rejects_malformed_scope_before_database_access(kwargs, message):
    args = {
        "league": "epl",
        "start_date": START,
        "end_date": END,
        "season": 2025,
    }
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        reconcile_fixture_backfill(db=None, **args)


def test_only_completed_fixture_windows_can_be_reopened():
    import pytest

    engine = _db()
    with Session(engine) as db:
        with pytest.raises(ValueError, match="only a completed fixture window"):
            restart_fixture_reconciliation(
                db, league="epl", start_date=START, end_date=END, season=2025
            )
    engine.dispose()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"start_date": dt.datetime(2025, 8, 1, tzinfo=UTC)}, "calendar dates"),
        ({"end_date": dt.datetime(2026, 5, 31, tzinfo=UTC)}, "calendar dates"),
        ({"season": True}, "valid start year"),
        ({"season": 2025.0}, "valid start year"),
        ({"league": ""}, "non-empty identifier"),
        ({"league": "x" * 65}, "non-empty identifier"),
    ],
)
def test_reopen_rejects_malformed_scope_before_database_access(kwargs, message):
    args = {
        "league": "epl",
        "start_date": START,
        "end_date": END,
        "season": 2025,
    }
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        restart_fixture_reconciliation(db=None, **args)


def test_duplicate_fixture_ids_in_provider_page_are_rejected_before_upserts():
    import pytest

    engine = _db()
    duplicate_page = [_fixture(1), _fixture(1, home_goals=4, away_goals=0)]
    with Session(engine) as db:
        with pytest.raises(ValueError, match="duplicate fixture IDs"):
            sync_next_fixture_page(
                db, league="epl", start_date=START, end_date=END,
                season=2025, api=FakeApi([duplicate_page]),
            )
        db.rollback()
        assert db.scalar(select(Match).where(Match.fixture_id == 1)) is None
    engine.dispose()

    
def test_fixture_id_collision_owned_by_another_provider_is_rejected():
    import pytest
    from app.engine.historical_backfill import _upsert_fixture
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        home = Team(sport="SOC", name="Other Home", short="OH")
        away = Team(sport="SOC", name="Other Away", short="OA")
        db.add_all([home, away])
        db.flush()
        existing = Match(
            sport="SOC", league="epl", ext_id="other-provider-1",
            fixture_id=1, home_id=home.id, away_id=away.id,
            kickoff=dt.datetime(2025, 8, 3, 15, tzinfo=UTC),
        )
        db.add(existing)
        db.commit()

        with pytest.raises(ValueError, match="fixture identity conflict"):
            _upsert_fixture(db, "epl", _fixture(1))
        db.rollback()
        preserved = db.scalar(select(Match).where(Match.ext_id == "other-provider-1"))
        assert preserved is not None
        assert preserved.fixture_id == 1
        assert preserved.home_id == home.id
    engine.dispose()


def test_duplicate_fixture_across_provider_pages_is_rejected_before_cursor_advance():
    import pytest

    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(1, home_goals=3, away_goals=0)]])
    with Session(engine) as db:
        first = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert first["status"] == "partial"
        db.commit()

        with pytest.raises(ValueError, match="already processed in an earlier page"):
            sync_next_fixture_page(
                db, league="epl", start_date=START, end_date=END, season=2025, api=api
            )
        db.rollback()
        state = db.scalar(select(HistoricalSyncState))
        assert state.cursor == "page:2;total:2"
        assert state.records_fetched == 1
        assert state.provider_record_ids == ["1"]
        assert len(db.scalars(select(Match)).all()) == 1
    engine.dispose()


def test_reconciliation_requires_exact_provider_fixture_identity_set():
    engine = _db()
    api = FakeApi([[_fixture(1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        match.fixture_id = 999
        db.commit()

        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result == {"status": "partial", "complete": False, "fetched": 1, "stored": 1}
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.status == "partial"
        assert "coverage mismatch" in state.error
    engine.dispose()



def test_reconciliation_rejects_mismatched_external_and_numeric_fixture_ids():
    engine = _db()
    api = FakeApi([[_fixture(1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        match.ext_id = "af-999"
        db.commit()

        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result == {"status": "partial", "complete": False, "fetched": 1, "stored": 1}
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.status == "partial"
        assert "coverage mismatch" in state.error
    engine.dispose()


def test_postgres_concurrent_fixture_workers_claim_distinct_pages():
    import os
    import threading
    import uuid
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    import pytest

    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url.startswith(("postgresql://", "postgresql+")):
        pytest.skip("requires PostgreSQL row-level locking")
    from sqlalchemy import create_engine
    engine = create_engine(database_url, pool_size=3, max_overflow=0)

    tag = uuid.uuid4().hex[:8]
    league = f"ci-{tag}"
    fixture_base = (int(tag, 16) % 20_000_000) * 100
    fixture_ids = [fixture_base + 1, fixture_base + 2]
    team_base = (int(tag, 16) % 100_000_000) * 10
    page_one_entered = threading.Event()
    release_page_one = threading.Event()
    second_started = threading.Event()
    calls = []
    calls_lock = threading.Lock()

    class BlockingApi:
        def iter_fixture_pages(self, requested_league, start_date, end_date, *,
                               season, start_page, expected_total_pages):
            with calls_lock:
                calls.append((start_page, expected_total_pages))
            if start_page == 1:
                page_one_entered.set()
                assert release_page_one.wait(timeout=10)
            total = 2
            first_fixture = _fixture(10)
            first_fixture["fixture_id"] = fixture_ids[0]
            second_fixture = _fixture(11)
            second_fixture["fixture_id"] = fixture_ids[1]
            for fixture in (first_fixture, second_fixture):
                fixture["home"] = f"CI Home {tag}"
                fixture["away"] = f"CI Away {tag}"
                fixture["home_api_id"] = team_base + 1
                fixture["away_api_id"] = team_base + 2
            pages = [[first_fixture], [second_fixture]]
            for page in range(start_page, total + 1):
                yield page, total, pages[page - 1]

    api = BlockingApi()

    def worker(*, mark_started=False):
        if mark_started:
            second_started.set()
        with Session(engine) as db:
            result = sync_next_fixture_page(
                db, league=league, start_date=START, end_date=END,
                season=2025, api=api,
            )
            db.commit()
            return result

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(worker)
            if not page_one_entered.wait(timeout=5):
                # Surface the worker's original exception instead of masking it
                # as an opaque event timeout in PostgreSQL CI.
                first.result(timeout=1)
                pytest.fail("first worker did not reach the provider page")
            second = pool.submit(worker, mark_started=True)
            assert second_started.wait(timeout=2)
            with pytest.raises(TimeoutError):
                second.result(timeout=0.2)
            release_page_one.set()
            first_result = first.result(timeout=10)
            second_result = second.result(timeout=10)

        assert first_result["page"] == 1
        assert second_result["page"] == 2
        assert sorted(calls) == [(1, None), (2, 2)]

        with Session(engine) as db:
            result = reconcile_fixture_backfill(
                db, league=league, start_date=START, end_date=END, season=2025
            )
            assert result == {
                "status": "complete", "complete": True, "fetched": 2, "stored": 2
            }
            db.commit()
    finally:
        release_page_one.set()
        with Session(engine) as cleanup:
            cleanup.query(Match).filter_by(league=league).delete()
            cleanup.query(HistoricalSyncState).filter_by(
                provider="api_football", sport="SOC", competition=league,
                data_type="fixtures", season="2025",
                window_key=f"{START:%Y%m%d}:{END:%Y%m%d}",
            ).delete()
            cleanup.commit()
        engine.dispose()


def test_existing_api_football_external_id_with_conflicting_numeric_id_is_rejected():
    import pytest
    from app.engine.historical_backfill import _upsert_fixture
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        home = Team(sport="SOC", name="Existing Home", short="EH", api_id=1001)
        away = Team(sport="SOC", name="Existing Away", short="EA", api_id=2001)
        db.add_all([home, away])
        db.flush()
        existing = Match(
            sport="SOC", league="epl", ext_id="af-1", fixture_id=999,
            home_id=home.id, away_id=away.id,
            kickoff=dt.datetime(2025, 8, 3, 15, tzinfo=UTC),
        )
        db.add(existing)
        db.commit()

        with pytest.raises(ValueError, match="fixture identity conflict"):
            _upsert_fixture(db, "epl", _fixture(1))

        db.rollback()
        preserved = db.scalar(select(Match).where(Match.ext_id == "af-1"))
        assert preserved.fixture_id == 999
        assert preserved.home_id == home.id
    engine.dispose()


def test_fixture_with_invalid_team_identity_is_rejected_before_writes():
    import pytest
    from app.engine.historical_backfill import _upsert_fixture

    engine = _db()
    fixture = _fixture(1)
    fixture["away_api_id"] = fixture["home_api_id"]
    with Session(engine) as db:
        with pytest.raises(ValueError, match="invalid or identical"):
            _upsert_fixture(db, "epl", fixture)
        db.rollback()
        assert db.scalar(select(Match)) is None
    engine.dispose()


def test_provider_fixture_outside_requested_window_is_rejected_before_upsert():
    import pytest

    engine = _db()
    outside = _fixture(1)
    outside["date"] = dt.datetime(2025, 7, 31, 23, 59, tzinfo=UTC)
    with Session(engine) as db:
        with pytest.raises(ValueError, match="outside the requested UTC date window"):
            sync_next_fixture_page(
                db, league="epl", start_date=START, end_date=END,
                season=2025, api=FakeApi([[outside]]),
            )
        db.rollback()
        assert db.scalar(select(Match)) is None
    engine.dispose()


def test_duplicate_provider_team_id_mapping_is_rejected_by_database_constraint():
    from sqlalchemy.exc import IntegrityError
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        first = Team(sport="SOC", name="Club One", short="C1", api_id=77)
        second = Team(sport="SOC", name="Club Two", short="C2", api_id=77)
        db.add(first)
        db.flush()
        db.add(second)
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
        assert db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == 77)) is None
    engine.dispose()


def test_provider_team_id_cannot_alias_another_existing_team_name():
    engine = _db()
    with Session(engine) as db:
        from app.engine.historical_backfill import _team
        from app.models import Team

        by_id = Team(sport="SOC", name="Old Club Name", short="OLD", api_id=88)
        by_name = Team(sport="SOC", name="Current Club Name", short="CUR", api_id=99)
        db.add_all([by_id, by_name])
        db.commit()

        with pytest.raises(ValueError, match="name belongs to team"):
            _team(db, "Current Club Name", 88)
    engine.dispose()


def test_invalid_final_score_is_rejected_before_any_existing_record_mutation():
    from app.engine.historical_backfill import _upsert_fixture
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        _upsert_fixture(db, "epl", _fixture(1, home_goals=2, away_goals=1))
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        original = (match.kickoff, match.home_id, match.away_id, match.home_score, match.away_score)
        team_count = len(db.scalars(select(Team)).all())

        malformed = _fixture(1, home_goals=None, away_goals=1)
        malformed["date"] = dt.datetime(2025, 9, 1, 18, tzinfo=UTC)
        malformed["home"] = "Renamed Home"
        malformed["home_api_id"] = 99001
        with pytest.raises(ValueError, match="invalid or incomplete goal totals"):
            _upsert_fixture(db, "epl", malformed)

        # Even if the caller handles the validation error and commits other work,
        # this rejected provider row must not leave partial team or match changes.
        db.commit()
        db.refresh(match)
        assert (match.kickoff, match.home_id, match.away_id, match.home_score, match.away_score) == original
        assert len(db.scalars(select(Team)).all()) == team_count
        assert db.scalar(select(Team).where(Team.api_id == 99001)) is None
    engine.dispose()


@pytest.mark.parametrize("cursor", ["reconcile:1junk", "reconcile:+1", "reconcile:01", "reconcile:1:2"])
def test_reconciliation_rejects_noncanonical_cursor_without_mutating_state(cursor):
    engine = _db()
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END,
            season=2025, api=FakeApi([[_fixture(1)]]),
        )
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        state.cursor = cursor
        state.status = "partial"
        db.commit()

        with pytest.raises(ValueError, match="fixture pages have not all been processed"):
            reconcile_fixture_backfill(
                db, league="epl", start_date=START, end_date=END, season=2025
            )
        db.refresh(state)
        assert state.cursor == cursor
        assert state.status == "partial"
    engine.dispose()


def test_reconciliation_rejects_negative_fetched_counter_before_mutation():
    engine = _db()
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END,
            season=2025, api=FakeApi([[_fixture(1)]]),
        )
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        state.records_fetched = -1
        db.commit()

        with pytest.raises(ValueError, match="fetched counter is invalid"):
            reconcile_fixture_backfill(
                db, league="epl", start_date=START, end_date=END, season=2025
            )
        db.refresh(state)
        assert state.status == "partial"
        assert state.records_fetched == -1
    engine.dispose()


def test_page_worker_rejects_noncanonical_cursor_before_provider_call():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(2)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        state.cursor = "page:2junk;total:2"
        db.commit()
        calls_before = list(api.calls)

        with pytest.raises(ValueError, match="malformed historical sync cursor"):
            sync_next_fixture_page(
                db, league="epl", start_date=START, end_date=END, season=2025, api=api
            )
        assert api.calls == calls_before
        db.refresh(state)
        assert state.cursor == "page:2junk;total:2"
    engine.dispose()


def test_historical_team_adopts_explicit_soccer_alias_without_duplicate():
    from app.engine.historical_backfill import _team
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        existing = Team(sport="SOC", name="Brighton and Hove Albion", short="BHA")
        db.add(existing)
        db.commit()

        resolved = _team(db, "Brighton", 88)
        assert resolved.id == existing.id
        assert resolved.api_id == 88
        assert len(db.scalars(select(Team).where(Team.sport == "SOC")).all()) == 1
    engine.dispose()


def test_historical_team_rejects_normalized_name_collision_without_new_mapping():
    from app.engine.historical_backfill import _team
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        db.add_all([
            Team(sport="SOC", name="Manchester City", short="MC"),
            Team(sport="SOC", name="Manchester City FC", short="MCFC"),
        ])
        db.commit()

        with pytest.raises(ValueError, match="ambiguous team identity"):
            _team(db, "Manchester City", 777)

        assert db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == 777)) is None
        assert len(db.scalars(select(Team).where(Team.sport == "SOC")).all()) == 2
    engine.dispose()


def test_historical_team_does_not_fuzzy_bind_provider_id():
    from app.engine.historical_backfill import _team
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        existing = Team(sport="SOC", name="Arsenal", short="ARS")
        db.add(existing)
        db.commit()

        created = _team(db, "Arsenall", 778)
        assert created.id != existing.id
        assert created.api_id == 778
        assert len(db.scalars(select(Team).where(Team.sport == "SOC")).all()) == 2
    engine.dispose()


def test_historical_team_rejects_ambiguous_label_even_when_provider_id_is_mapped():
    from app.engine.historical_backfill import _team
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        db.add_all([
            Team(sport="SOC", name="Manchester City", short="MC"),
            Team(sport="SOC", name="Manchester City FC", short="MCFC"),
            Team(sport="SOC", name="Mapped Club", short="MAPPED", api_id=779),
        ])
        db.commit()

        with pytest.raises(ValueError, match="ambiguous team identity"):
            _team(db, "Manchester City", 779)

        mapped = db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == 779))
        assert mapped.name == "Mapped Club"
    engine.dispose()
