"""PostgreSQL concurrency integration test for the append-only odds writer.

The test creates an isolated temporary schema and drops it afterward; it does
not leave test rows in the configured database.
"""
import datetime as dt
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import Base, engine
from app.models import OddsMarketSnapshot, PersistedOddsObservation
from app.providers.odds.observation_views import ExecutableMarket
from app.providers.odds.persistence import persist_executable_market


if engine.dialect.name != "postgresql":
    pytest.skip("requires PostgreSQL", allow_module_level=True)


def test_concurrent_identical_writer_calls_are_idempotent():
    schema = "odds_writer_" + uuid.uuid4().hex[:12]
    now = dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)
    market = ExecutableMarket(
        provider="test-provider",
        provider_event_id="concurrent-event",
        bookmaker_key="concurrent-book",
        bookmaker_title="Concurrent test",
        market_key="h2h",
        period="provider_default",
        observed_at=now,
        received_at=now,
        raw_payload_hash="c" * 64,
        normalizer_version="test-v1",
        outcomes=(("home", 2.1, None), ("draw", 3.1, None), ("away", 3.2, None)),
    )
    barrier = threading.Barrier(2)

    with engine.connect() as admin:
        admin.execute(text(f'CREATE SCHEMA "{schema}"'))
        admin.commit()
        try:
            admin.execute(text(f'SET search_path TO "{schema}"'))
            Base.metadata.create_all(
                admin,
                tables=[OddsMarketSnapshot.__table__, PersistedOddsObservation.__table__],
            )
            admin.commit()

            def write_once():
                with engine.connect() as connection:
                    connection.execute(text(f'SET search_path TO "{schema}"'))
                    connection.commit()
                    try:
                        with Session(bind=connection) as session:
                            barrier.wait(timeout=10)
                            snapshot, created = persist_executable_market(session, market)
                            snapshot_id = snapshot.id
                            session.commit()
                            return snapshot_id, created
                    finally:
                        connection.execute(text("RESET search_path"))
                        connection.commit()

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: write_once(), range(2)))

            assert results[0][0] == results[1][0]
            assert sorted(result[1] for result in results) == [False, True]
            admin.execute(text(f'SET search_path TO "{schema}"'))
            counts = admin.execute(text(
                "SELECT (SELECT count(*) FROM odds_market_snapshots), "
                "(SELECT count(*) FROM odds_observations)"
            )).one()
            assert tuple(counts) == (1, 3)
            admin.commit()
        finally:
            admin.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            admin.execute(text("SET search_path TO public"))
            admin.commit()
