"""PostgreSQL contract tests for injury append-only uniqueness semantics.

These tests exercise the exact two-partial-index strategy documented in
player-data-contract.md. They intentionally use isolated test tables: the
production injury tables and migration remain gated until this contract passes.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
import datetime as dt

import pytest
from sqlalchemy import (
    Column,
    DateTime,
    event,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    insert,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from app.ingest.injury_persistence import persist_injury_fetch_envelope_with_retry

from app.db import engine


if engine.dialect.name != "postgresql":
    pytest.skip("requires PostgreSQL DATABASE_URL", allow_module_level=True)


@pytest.fixture
def injury_constraint_tables():
    metadata = MetaData()
    fetches = Table(
        "test_injury_constraint_fetches",
        metadata,
        Column("fetch_id", String(80), primary_key=True),
    )
    observations = Table(
        "test_injury_constraint_observations",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("fetch_id", String(80), ForeignKey(fetches.c.fetch_id), nullable=False),
        Column("provider_player_id", String(32), nullable=False),
        Column("provider_team_id", String(32), nullable=False),
        Column("provider_fixture_id", String(32), nullable=True),
        Column("payload_hash", String(64), nullable=False),
    )
    Index(
        "uq_test_injury_obs_fixture_known",
        observations.c.fetch_id,
        observations.c.provider_player_id,
        observations.c.provider_team_id,
        observations.c.provider_fixture_id,
        unique=True,
        postgresql_where=observations.c.provider_fixture_id.is_not(None),
    )
    Index(
        "uq_test_injury_obs_fixture_null",
        observations.c.fetch_id,
        observations.c.provider_player_id,
        observations.c.provider_team_id,
        unique=True,
        postgresql_where=observations.c.provider_fixture_id.is_(None),
    )
    metadata.create_all(engine)
    try:
        yield fetches, observations
    finally:
        metadata.drop_all(engine)


def _observation(fetch_id, fixture_id, payload_hash="a" * 64):
    return {
        "fetch_id": fetch_id,
        "provider_player_id": "8123",
        "provider_team_id": "39",
        "provider_fixture_id": fixture_id,
        "payload_hash": payload_hash,
    }


def test_partial_indexes_reject_duplicate_null_and_known_fixture_keys(injury_constraint_tables):
    fetches, observations = injury_constraint_tables
    with engine.begin() as connection:
        connection.execute(insert(fetches).values(fetch_id="fetch-unique"))
        connection.execute(insert(observations).values(_observation("fetch-unique", None)))
        connection.execute(insert(observations).values(_observation("fetch-unique", "777")))

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(insert(observations).values(_observation("fetch-unique", None)))

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(insert(observations).values(_observation("fetch-unique", "777")))


def test_partial_indexes_allow_distinct_fixture_keys_but_reject_changed_payload_for_same_identity(injury_constraint_tables):
    fetches, observations = injury_constraint_tables
    with engine.begin() as connection:
        connection.execute(insert(fetches).values(fetch_id="fetch-distinct"))
        connection.execute(insert(observations).values(_observation("fetch-distinct", None)))
        connection.execute(insert(observations).values(_observation("fetch-distinct", "777")))
        connection.execute(insert(observations).values(_observation("fetch-distinct", "778")))

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                insert(observations).values(
                    _observation("fetch-distinct", None, payload_hash="b" * 64)
                )
            )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                insert(observations).values(
                    _observation("fetch-distinct", "777", payload_hash="c" * 64)
                )
            )


@pytest.mark.parametrize("fixture_id", [None, "777"])
def test_concurrent_duplicate_fixture_insert_has_one_winner(injury_constraint_tables, fixture_id):
    fetches, observations = injury_constraint_tables
    with engine.begin() as connection:
        connection.execute(insert(fetches).values(fetch_id="fetch-race"))

    barrier = Barrier(2)

    def attempt_insert():
        barrier.wait(timeout=10)
        try:
            with engine.begin() as connection:
                connection.execute(
                    insert(observations).values(_observation("fetch-race", fixture_id))
                )
            return "inserted"
        except IntegrityError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: attempt_insert(), range(2)))

    assert sorted(outcomes) == ["conflict", "inserted"]

def test_concurrent_duplicate_fetch_id_insert_has_one_winner(injury_constraint_tables):
    fetches, _observations = injury_constraint_tables
    barrier = Barrier(2)

    def attempt_insert():
        barrier.wait(timeout=10)
        try:
            with engine.begin() as connection:
                connection.execute(insert(fetches).values(fetch_id="fetch-header-race"))
            return "inserted"
        except IntegrityError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: attempt_insert(), range(2)))

    assert sorted(outcomes) == ["conflict", "inserted"]



class RetryBase(DeclarativeBase):
    pass


class RetryFetch(RetryBase):
    __tablename__ = "test_injury_retry_fetches"
    __table_args__ = (Index("uq_test_injury_retry_fetch_id", "fetch_id", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fetch_id: Mapped[str] = mapped_column(String(80), nullable=False)
    sport: Mapped[str] = mapped_column(String(4), nullable=False)
    league: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_league_id: Mapped[str] = mapped_column(String(32), nullable=False)
    season: Mapped[int] = mapped_column(Integer, nullable=False)
    query_date: Mapped[str] = mapped_column(String(10), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(24), nullable=False)
    coverage_evidence_ref: Mapped[str | None] = mapped_column(String(200))
    error_code: Mapped[str | None] = mapped_column(String(40))
    result_count: Mapped[int | None] = mapped_column(Integer)
    normalizer_version: Mapped[str] = mapped_column(String(40), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class RetryObservation(RetryBase):
    __tablename__ = "test_injury_retry_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fetch_id: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_player_id: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_team_id: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_fixture_id: Mapped[str | None] = mapped_column(String(32))
    status_raw: Mapped[str | None] = mapped_column(String(80))
    reason_raw: Mapped[str | None] = mapped_column(String(120))
    status_normalized: Mapped[str] = mapped_column(String(24), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)


Index(
    "uq_test_injury_retry_obs_fixture_known",
    RetryObservation.fetch_id,
    RetryObservation.provider_player_id,
    RetryObservation.provider_team_id,
    RetryObservation.provider_fixture_id,
    unique=True,
    postgresql_where=RetryObservation.provider_fixture_id.is_not(None),
)
Index(
    "uq_test_injury_retry_obs_fixture_null",
    RetryObservation.fetch_id,
    RetryObservation.provider_player_id,
    RetryObservation.provider_team_id,
    unique=True,
    postgresql_where=RetryObservation.provider_fixture_id.is_(None),
)


def test_retry_coordinator_recovers_concurrent_same_fetch_id_in_fresh_transaction():
    RetryBase.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    envelope = {
        "fetch_id": "fetch-coordinator-race",
        "sport": "SOC",
        "league": "epl",
        "provider_league_id": "39",
        "season": 2026,
        "query_date": "2026-12-30",
        "provider": "api_football",
        "observed_at": dt.datetime(2026, 12, 30, 12, tzinfo=dt.timezone.utc),
        "coverage_status": "partial",
        "coverage_evidence_ref": None,
        "error_code": None,
        "result_count": 1,
        "normalizer_version": "injuries-v1",
        "payload_hash": "f" * 64,
        "observations": [{
            "provider_player_id": "8123",
            "provider_team_id": "39",
            "provider_fixture_id": None,
            "status_raw": "Questionable",
            "reason_raw": "Ankle",
            "status_normalized": "questionable",
            "payload_hash": "a" * 64,
        }],
    }
    barrier = Barrier(2)
    lock = Lock()
    initial_reads = {"count": 0}

    def synchronize_initial_empty_reads(_conn, _cursor, statement, _parameters, _context, _many):
        sql = statement.strip().upper()
        if sql.startswith("SELECT") and "FROM TEST_INJURY_RETRY_FETCHES" in sql:
            with lock:
                should_wait = initial_reads["count"] < 2
                initial_reads["count"] += 1 if should_wait else 0
            if should_wait:
                barrier.wait(timeout=10)

    event.listen(engine, "after_cursor_execute", synchronize_initial_empty_reads)
    try:
        def persist():
            return persist_injury_fetch_envelope_with_retry(
                factory,
                envelope,
                fetch_model=RetryFetch,
                observation_model=RetryObservation,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _index: persist(), range(2)))

        assert sorted(result["status"] for result in results) == [
            "already_persisted", "inserted",
        ]
        with factory() as session:
            assert session.query(RetryFetch).filter_by(
                fetch_id="fetch-coordinator-race",
            ).count() == 1
            assert session.query(RetryObservation).filter_by(
                fetch_id="fetch-coordinator-race",
            ).count() == 1
    finally:
        event.remove(engine, "after_cursor_execute", synchronize_initial_empty_reads)
        RetryBase.metadata.drop_all(engine)
