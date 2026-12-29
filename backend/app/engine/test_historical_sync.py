import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.historical_sync import (
    SyncScope, begin_sync, finish_sync, get_or_create_sync_state,
)
from app.models import HistoricalSyncState


UTC = dt.timezone.utc
T0 = dt.datetime(2026, 1, 1, tzinfo=UTC)
SCOPE = SyncScope("api_football", "SOC", "epl", "fixtures", "2025")


def _utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _db():
    return create_engine("sqlite:///:memory:")



def test_postgres_existing_sync_scope_row_lock_serializes_workers():
    import os
    import threading
    import uuid
    from concurrent.futures import ThreadPoolExecutor, TimeoutError

    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url.startswith(("postgresql://", "postgresql+")):
        pytest.skip("requires PostgreSQL row-level locking")
    engine = create_engine(database_url, pool_size=3, max_overflow=0)
    scope = SyncScope(
        "api_football", "SOC", "epl", "fixtures",
        f"lock-{uuid.uuid4().hex[:10]}", "20261201:20261207",
    )
    started = threading.Event()

    try:
        with Session(engine) as setup:
            row = get_or_create_sync_state(setup, scope)
            setup.commit()
            row_id = row.id

        first = Session(engine)
        first_row = get_or_create_sync_state(first, scope)
        assert first_row.id == row_id

        def competing_worker():
            started.set()
            with Session(engine) as second:
                row = get_or_create_sync_state(second, scope)
                second.commit()
                return row.id

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(competing_worker)
            assert started.wait(timeout=2)
            # Prove the competing SELECT FOR UPDATE is actually blocked.
            with pytest.raises(TimeoutError):
                future.result(timeout=0.2)
            first.commit()
            assert future.result(timeout=5) == row_id
        first.close()
    finally:
        with Session(engine) as cleanup:
            cleanup.query(HistoricalSyncState).filter_by(
                provider=scope.provider, sport=scope.sport,
                competition=scope.competition, data_type=scope.data_type,
                season=scope.season, window_key=scope.window_key,
            ).delete()
            cleanup.commit()
        engine.dispose()


def test_sync_scope_is_unique_and_idempotent():
    engine = _db()
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        first = get_or_create_sync_state(db, SCOPE)
        second = get_or_create_sync_state(db, SCOPE)
        assert first.id == second.id
        assert db.query(HistoricalSyncState).count() == 1
    engine.dispose()


def test_only_completed_window_advances_watermark_and_counters_accumulate():
    engine = _db()
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        row = begin_sync(db, SCOPE, at=T0)
        finish_sync(db, row, status="partial", fetched=20, inserted=18,
                    cursor="page-2", window_end=T0, at=T0)
        assert row.window_end is None
        assert row.cursor == "page-2"
        finish_sync(db, row, status="complete", fetched=5, inserted=4,
                    skipped=1, window_start=T0, window_end=T0 + dt.timedelta(days=7),
                    at=T0 + dt.timedelta(days=1))
        assert _utc(row.window_end) == T0 + dt.timedelta(days=7)
        assert _utc(row.last_success_at) == T0 + dt.timedelta(days=1)
        assert row.records_fetched == 25
        assert row.records_inserted == 22
        assert row.records_skipped == 1
    engine.dispose()


def test_failed_sync_does_not_advance_watermark():
    engine = _db()
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        row = begin_sync(db, SCOPE, at=T0)
        finish_sync(db, row, status="failed", fetched=3, error="provider timeout", at=T0)
        assert row.status == "failed"
        assert row.window_end is None
        assert row.last_success_at is None
        assert row.error == "provider timeout"
    engine.dispose()


def test_sync_rejects_backwards_watermark_and_negative_counters():
    engine = _db()
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        row = begin_sync(db, SCOPE, at=T0)
        finish_sync(db, row, status="complete", window_end=T0 + dt.timedelta(days=5), at=T0)
        with pytest.raises(ValueError, match="backwards"):
            finish_sync(db, row, status="complete", window_end=T0, at=T0)
        with pytest.raises(ValueError, match="non-negative"):
            finish_sync(db, row, status="partial", fetched=-1)
    engine.dispose()


def test_distinct_date_windows_have_independent_sync_states():
    engine = _db()
    Base.metadata.create_all(engine)
    first_window = SyncScope("api_football", "SOC", "epl", "fixtures", "2025", "20250801:20250831")
    second_window = SyncScope("api_football", "SOC", "epl", "fixtures", "2025", "20250901:20250930")
    with Session(engine) as db:
        first = get_or_create_sync_state(db, first_window)
        second = get_or_create_sync_state(db, second_window)
        assert first.id != second.id
        assert db.query(HistoricalSyncState).count() == 2
        assert first.season == second.season == "2025"
    engine.dispose()
