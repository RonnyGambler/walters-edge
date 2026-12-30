"""PostgreSQL integration tests for database-enforced injury append-only storage."""
import datetime as dt

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import DBAPIError

from app.db import engine
from app.models import InjuryReportFetch, InjuryReportObservation


if engine.dialect.name != "postgresql":
    pytest.skip("requires PostgreSQL DATABASE_URL and migration 0020", allow_module_level=True)


def test_real_injury_tables_reject_update_and_delete():
    fetch_id = "append-only-trigger-contract-test"
    observed_at = dt.datetime(2026, 12, 30, 12, tzinfo=dt.timezone.utc)

    with engine.connect() as connection:
        outer = connection.begin()
        try:
            connection.execute(insert(InjuryReportFetch.__table__).values(
                fetch_id=fetch_id,
                sport="SOC",
                league="epl",
                provider_league_id="39",
                season=2026,
                query_date="2026-12-30",
                provider="api_football",
                observed_at=observed_at,
                coverage_status="partial",
                coverage_evidence_ref=None,
                error_code=None,
                result_count=1,
                normalizer_version="injuries-v1",
                payload_hash="a" * 64,
            ))
            connection.execute(insert(InjuryReportObservation.__table__).values(
                fetch_id=fetch_id,
                provider_player_id="8123",
                provider_team_id="39",
                provider_fixture_id=None,
                status_raw="Questionable",
                reason_raw="Ankle",
                status_normalized="questionable",
                payload_hash="b" * 64,
            ))

            mutations = (
                "UPDATE injury_report_fetches SET league = 'laliga' WHERE fetch_id = :fetch_id",
                "DELETE FROM injury_report_fetches WHERE fetch_id = :fetch_id",
                "UPDATE injury_report_observations SET status_normalized = 'out' WHERE fetch_id = :fetch_id",
                "DELETE FROM injury_report_observations WHERE fetch_id = :fetch_id",
            )
            for statement in mutations:
                savepoint = connection.begin_nested()
                with pytest.raises(DBAPIError, match="append-only"):
                    connection.execute(text(statement), {"fetch_id": fetch_id})
                savepoint.rollback()
        finally:
            outer.rollback()
