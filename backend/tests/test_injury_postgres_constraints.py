"""PostgreSQL contract tests for injury append-only uniqueness semantics.

These tests exercise the exact two-partial-index strategy documented in
player-data-contract.md. They intentionally use isolated test tables: the
production injury tables and migration remain gated until this contract passes.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import (
    Column,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    insert,
)
from sqlalchemy.exc import IntegrityError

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
        observations.c.payload_hash,
        unique=True,
        postgresql_where=observations.c.provider_fixture_id.is_not(None),
    )
    Index(
        "uq_test_injury_obs_fixture_null",
        observations.c.fetch_id,
        observations.c.provider_player_id,
        observations.c.provider_team_id,
        observations.c.payload_hash,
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


def test_partial_indexes_allow_distinct_fixture_or_payload_keys(injury_constraint_tables):
    fetches, observations = injury_constraint_tables
    with engine.begin() as connection:
        connection.execute(insert(fetches).values(fetch_id="fetch-distinct"))
        connection.execute(insert(observations).values(_observation("fetch-distinct", None)))
        connection.execute(insert(observations).values(_observation("fetch-distinct", "777")))
        connection.execute(insert(observations).values(_observation("fetch-distinct", "778")))
        connection.execute(
            insert(observations).values(
                _observation("fetch-distinct", None, payload_hash="b" * 64)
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
