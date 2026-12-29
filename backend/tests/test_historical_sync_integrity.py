"""Strict input validation for the historical synchronization ledger."""
import datetime as dt

import pytest

from app.engine.historical_sync import finish_sync
from app.models import HistoricalSyncState


def state():
    return HistoricalSyncState(
        provider="test",
        sport="SOC",
        competition="epl",
        data_type="fixtures",
        season="2026",
        window_key="20260701:20270630",
        status="running",
        records_fetched=0,
        records_inserted=0,
        records_updated=0,
        records_skipped=0,
        records_rejected=0,
        normalizer_version="v1",
    )


@pytest.mark.parametrize("field", ["fetched", "inserted", "updated", "skipped", "rejected"])
def test_finish_sync_rejects_boolean_counters(field):
    row = state()
    with pytest.raises(ValueError, match="non-negative integers"):
        finish_sync(row=row, db=None, status="partial", **{field: True})
    assert row.records_fetched == 0
    assert row.records_inserted == 0
    assert row.records_updated == 0
    assert row.records_skipped == 0
    assert row.records_rejected == 0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"normalizer_version": ""}, "normalizer_version"),
        ({"normalizer_version": None}, "normalizer_version"),
        ({"normalizer_version": "x" * 41}, "normalizer_version"),
        ({"error": 123}, "sync error"),
        ({"error": "x" * 501}, "sync error"),
        ({"window_start": "2026-07-01"}, "window_start"),
        ({"window_end": "2027-06-30"}, "window_end"),
    ],
)
def test_finish_sync_rejects_malformed_metadata(kwargs, message):
    with pytest.raises(ValueError, match=message):
        finish_sync(row=state(), db=None, status="partial", **kwargs)


def test_finish_sync_compares_naive_and_aware_window_timestamps_as_utc():
    row = state()
    with pytest.raises(ValueError, match="cannot precede"):
        finish_sync(
            row=row,
            db=None,
            status="complete",
            window_start=dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc),
            window_end=dt.datetime(2026, 12, 31, 23, 0),
        )
    assert row.status == "running"
    assert row.records_fetched == 0
    assert row.records_inserted == 0
    assert row.records_updated == 0
    assert row.records_skipped == 0
    assert row.records_rejected == 0
    assert row.window_start is None
    assert row.window_end is None
    assert row.last_success_at is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"cursor": 12}, "sync cursor"),
        ({"cursor": "x" * 121}, "sync cursor"),
        ({"at": "2026-12-29T00:00:00Z"}, "completion timestamp"),
        ({"status": []}, "status must"),
    ],
)
def test_finish_sync_rejects_invalid_cursor_timestamp_and_status(kwargs, message):
    row = state()
    with pytest.raises(ValueError, match=message):
        finish_sync(row=row, db=None, status=kwargs.pop("status", "partial"), **kwargs)
    assert row.status == "running"
    assert row.cursor is None
    assert row.records_fetched == 0


def test_begin_sync_rejects_invalid_timestamp_before_state_creation():
    from app.engine.historical_sync import begin_sync, SyncScope

    with pytest.raises(ValueError, match="attempt timestamp"):
        begin_sync(
            db=None,
            scope=SyncScope("test", "SOC", "epl", "fixtures"),
            at="2026-12-29T00:00:00Z",
        )



@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"start_date": dt.datetime(2025, 8, 1, tzinfo=dt.timezone.utc)}, "calendar dates"),
        ({"end_date": dt.datetime(2026, 5, 31, tzinfo=dt.timezone.utc)}, "calendar dates"),
        ({"season": True}, "valid start year"),
        ({"season": 2025.0}, "valid start year"),
        ({"league": "unknown"}, "not supported"),
    ],
)
def test_fixture_backfill_rejects_malformed_scope_before_database_access(kwargs, message):
    from app.engine.historical_backfill import sync_next_fixture_page

    args = {
        "league": "epl",
        "start_date": dt.date(2025, 8, 1),
        "end_date": dt.date(2026, 5, 31),
        "season": 2025,
    }
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        sync_next_fixture_page(db=None, **args)
