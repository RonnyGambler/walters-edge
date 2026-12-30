"""Integration tests for the real injury ORM models and persistence writer."""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.ingest.injury_envelopes import build_injury_fetch_envelope
from app.ingest.injury_persistence import persist_injury_fetch_envelope_with_retry
from app.models import InjuryReportFetch, InjuryReportObservation


UTC = dt.timezone.utc
OBSERVED_AT = dt.datetime(2026, 12, 30, 12, tzinfo=UTC)


def _envelope(fetch_id="orm-fetch-1", *, status="questionable"):
    report = {
        "sport": "SOC",
        "league": "epl",
        "league_api_id": 39,
        "season": 2026,
        "query_date": "2026-12-30",
        "coverage_status": "partial",
        "coverage_evidence_ref": None,
        "error_code": None,
        "result_count": 1,
        "rows": [{
            "player_api_id": 8123,
            "team_api_id": 39,
            "fixture_api_id": None,
            "status_raw": "Questionable",
            "reason_raw": "Ankle",
            "status": status,
        }],
    }
    return build_injury_fetch_envelope(
        report,
        fetch_id=fetch_id,
        observed_at=OBSERVED_AT,
        provider="api_football",
        normalizer_version="injuries-v1",
    )


@pytest.fixture
def injury_orm_factory():
    engine = create_engine("sqlite://")
    tables = [InjuryReportFetch.__table__, InjuryReportObservation.__table__]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine, tables=tables)
        engine.dispose()


def _persist(factory, envelope):
    return persist_injury_fetch_envelope_with_retry(
        factory,
        envelope,
        fetch_model=InjuryReportFetch,
        observation_model=InjuryReportObservation,
    )


def test_real_orm_models_persist_and_retry_exact_envelope(injury_orm_factory):
    envelope = _envelope()
    inserted = _persist(injury_orm_factory, envelope)
    retried = _persist(injury_orm_factory, envelope)

    assert inserted == {
        "status": "inserted",
        "fetch_id": "orm-fetch-1",
        "observation_count": 1,
    }
    assert retried["status"] == "already_persisted"
    with injury_orm_factory() as session:
        assert session.query(InjuryReportFetch).count() == 1
        row = session.query(InjuryReportObservation).one()
        assert row.provider_fixture_id is None
        assert row.status_normalized == "questionable"


def test_real_orm_models_reject_unsupported_normalized_status(injury_orm_factory):
    envelope = _envelope(status="not-a-supported-status")
    with pytest.raises(IntegrityError):
        _persist(injury_orm_factory, envelope)
    with injury_orm_factory() as session:
        assert session.query(InjuryReportFetch).count() == 0
        assert session.query(InjuryReportObservation).count() == 0


def test_real_orm_models_reject_duplicate_nullable_fixture_identity(injury_orm_factory):
    envelope = _envelope()
    with injury_orm_factory() as session:
        with session.begin():
            session.add(InjuryReportFetch(
                fetch_id=envelope["fetch_id"],
                sport=envelope["sport"],
                league=envelope["league"],
                provider_league_id=envelope["provider_league_id"],
                season=envelope["season"],
                query_date=envelope["query_date"],
                provider=envelope["provider"],
                observed_at=OBSERVED_AT,
                coverage_status=envelope["coverage_status"],
                coverage_evidence_ref=envelope["coverage_evidence_ref"],
                error_code=envelope["error_code"],
                result_count=envelope["result_count"],
                normalizer_version=envelope["normalizer_version"],
                payload_hash=envelope["payload_hash"],
            ))
            values = envelope["observations"][0]
            session.add(InjuryReportObservation(
                fetch_id=envelope["fetch_id"],
                provider_player_id=values["provider_player_id"],
                provider_team_id=values["provider_team_id"],
                provider_fixture_id=None,
                status_raw=values["status_raw"],
                reason_raw=values["reason_raw"],
                status_normalized=values["status_normalized"],
                payload_hash=values["payload_hash"],
            ))
        with pytest.raises(IntegrityError):
            with session.begin():
                values = envelope["observations"][0]
                session.add(InjuryReportObservation(
                    fetch_id=envelope["fetch_id"],
                    provider_player_id=values["provider_player_id"],
                    provider_team_id=values["provider_team_id"],
                    provider_fixture_id=None,
                    status_raw=values["status_raw"],
                    reason_raw=values["reason_raw"],
                    status_normalized=values["status_normalized"],
                    payload_hash="f" * 64,
                ))


@pytest.mark.parametrize(
    ("coverage_status", "result_count"),
    [("partial", None), ("empty_unknown", None)],
)
def test_real_orm_models_reject_missing_count_for_counted_coverage(
    injury_orm_factory, coverage_status, result_count,
):
    envelope = _envelope()
    with injury_orm_factory() as session:
        with pytest.raises(IntegrityError):
            with session.begin():
                session.add(InjuryReportFetch(
                    fetch_id=envelope["fetch_id"],
                    sport=envelope["sport"],
                    league=envelope["league"],
                    provider_league_id=envelope["provider_league_id"],
                    season=envelope["season"],
                    query_date=envelope["query_date"],
                    provider=envelope["provider"],
                    observed_at=OBSERVED_AT,
                    coverage_status=coverage_status,
                    coverage_evidence_ref=None,
                    error_code=None,
                    result_count=result_count,
                    normalizer_version=envelope["normalizer_version"],
                    payload_hash=envelope["payload_hash"],
                ))
