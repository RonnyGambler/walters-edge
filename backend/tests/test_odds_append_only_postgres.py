"""PostgreSQL integration test for database-enforced odds append-only triggers."""
import datetime as dt
import uuid

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import DBAPIError

from app.db import engine
from app.models import OddsMarketSnapshot, PersistedOddsObservation


if engine.dialect.name != "postgresql":
    pytest.skip("requires PostgreSQL DATABASE_URL and Alembic revision 0021", allow_module_level=True)


def test_postgres_odds_tables_reject_direct_update_and_delete():
    suffix = uuid.uuid4().hex[:16]
    observed = dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)

    with engine.connect() as connection:
        outer = connection.begin()
        try:
            result = connection.execute(insert(OddsMarketSnapshot.__table__).values(
                provider="test-provider",
                provider_event_id=f"trigger-test-{suffix}",
                bookmaker_key=f"book-{suffix}",
                bookmaker_title="Trigger test",
                market_key="h2h",
                period="provider_default",
                observed_at=observed,
                received_at=observed,
                raw_payload_hash="a" * 64,
                normalizer_version="test-v1",
            ))
            snapshot_id = result.inserted_primary_key[0]
            connection.execute(insert(PersistedOddsObservation.__table__).values(
                snapshot_id=snapshot_id,
                outcome_key="home",
                outcome_name="Home",
                line=None,
                line_key="__NULL__",
                odds_decimal="1.95",
                observation_fingerprint="b" * 64,
            ))

            statements = (
                ("UPDATE odds_market_snapshots SET bookmaker_title = 'Changed' WHERE id = :id", snapshot_id),
                ("DELETE FROM odds_market_snapshots WHERE id = :id", snapshot_id),
                ("UPDATE odds_observations SET odds_decimal = 2.10 WHERE snapshot_id = :id", snapshot_id),
                ("DELETE FROM odds_observations WHERE snapshot_id = :id", snapshot_id),
            )
            for statement, row_id in statements:
                savepoint = connection.begin_nested()
                with pytest.raises(DBAPIError, match="odds history is append-only"):
                    connection.execute(text(statement), {"id": row_id})
                savepoint.rollback()
        finally:
            outer.rollback()
