"""Durable, resumable bookkeeping for historical provider synchronization.

This module intentionally does not call providers or commit caller transactions.
The ingestion worker owns fetching/upserts; it records progress in the same DB
transaction as the corresponding data writes.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import HistoricalSyncState, now


VALID_STATUSES = {"never_started", "running", "partial", "complete", "failed"}


def _utc(value: dt.datetime) -> dt.datetime:
    """Normalize SQLite's naive UTC datetimes and aware datetimes for safe ordering."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


@dataclass(frozen=True)
class SyncScope:
    provider: str
    sport: str
    competition: str
    data_type: str
    season: str = ""
    window_key: str = ""

    def validate(self) -> None:
        limits = (("provider", self.provider, 40), ("sport", self.sport, 8),
                  ("competition", self.competition, 40), ("data_type", self.data_type, 24),
                  ("season", self.season, 16), ("window_key", self.window_key, 24))
        for name, value, limit in limits:
            if not isinstance(value, str) or len(value) > limit or (name not in {"season", "window_key"} and not value.strip()):
                raise ValueError(f"invalid sync scope field: {name}")


def get_or_create_sync_state(db: Session, scope: SyncScope) -> HistoricalSyncState:
    scope.validate()
    filters = dict(provider=scope.provider, sport=scope.sport,
                   competition=scope.competition, data_type=scope.data_type,
                   season=scope.season, window_key=scope.window_key)
    row = db.scalar(select(HistoricalSyncState).where(
        *(getattr(HistoricalSyncState, key) == value for key, value in filters.items())
    ).with_for_update())
    if row is not None:
        return row
    row = HistoricalSyncState(**filters, status="never_started")
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        row = db.scalar(select(HistoricalSyncState).where(
            *(getattr(HistoricalSyncState, key) == value for key, value in filters.items())
        ).with_for_update())
        if row is None:
            raise
    return row


def begin_sync(db: Session, scope: SyncScope, *, at: dt.datetime | None = None) -> HistoricalSyncState:
    if at is not None and not isinstance(at, dt.datetime):
        raise ValueError("sync attempt timestamp must be a datetime")
    stamp = at or now()
    row = get_or_create_sync_state(db, scope)
    row.status = "running"
    row.last_attempt_at = stamp
    row.error = None
    row.updated_at = stamp
    return row


def finish_sync(
    db: Session,
    row: HistoricalSyncState,
    *,
    status: str,
    fetched: int = 0,
    inserted: int = 0,
    updated: int = 0,
    skipped: int = 0,
    rejected: int = 0,
    cursor: str | None = None,
    window_start: dt.datetime | None = None,
    window_end: dt.datetime | None = None,
    normalizer_version: str = "v1",
    error: str | None = None,
    at: dt.datetime | None = None,
) -> HistoricalSyncState:
    if not isinstance(status, str) or status not in {"partial", "complete", "failed"}:
        raise ValueError("status must be partial, complete or failed")
    if cursor is not None and (not isinstance(cursor, str) or len(cursor) > 120):
        raise ValueError("sync cursor must be a string of at most 120 characters")
    if at is not None and not isinstance(at, dt.datetime):
        raise ValueError("sync completion timestamp must be a datetime")
    counts = (fetched, inserted, updated, skipped, rejected)
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in counts):
        raise ValueError("sync counters must be non-negative integers")
    if window_start is not None and not isinstance(window_start, dt.datetime):
        raise ValueError("sync window_start must be a datetime")
    if window_end is not None and not isinstance(window_end, dt.datetime):
        raise ValueError("sync window_end must be a datetime")
    if window_start is not None and window_end is not None and _utc(window_end) < _utc(window_start):
        raise ValueError("sync window_end cannot precede window_start")
    if not isinstance(normalizer_version, str) or not normalizer_version.strip() or len(normalizer_version) > 40:
        raise ValueError("sync normalizer_version must be a non-empty string of at most 40 characters")
    if error is not None and (not isinstance(error, str) or len(error) > 500):
        raise ValueError("sync error must be a string of at most 500 characters")

    # Validate monotonicity before mutating the ORM object. Callers may catch a
    # ValueError and still commit their surrounding transaction.
    if (
        status == "complete"
        and window_end is not None
        and row.window_end is not None
        and _utc(window_end) < _utc(row.window_end)
    ):
        raise ValueError("completed sync watermark cannot move backwards")

    stamp = at or now()
    row.status = status
    row.records_fetched += fetched
    row.records_inserted += inserted
    row.records_updated += updated
    row.records_skipped += skipped
    row.records_rejected += rejected
    row.normalizer_version = normalizer_version
    row.error = error
    row.updated_at = stamp
    if cursor is not None:
        row.cursor = cursor
    # Only a fully reconciled window advances the durable date watermark.
    if status == "complete":
        if window_start is not None:
            row.window_start = window_start
        if window_end is not None:
            row.window_end = window_end
        row.last_success_at = stamp
    return row
