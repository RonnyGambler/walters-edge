"""Offline tests for the captured injury-report orchestration boundary."""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.ingest.injury_capture import persist_captured_injury_report
from app.models import InjuryReportFetch, InjuryReportObservation


UTC = dt.timezone.utc
CAPTURED_AT = dt.datetime(2026, 12, 30, 13, tzinfo=UTC)


def _report():
    return {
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
            "status": "questionable",
        }],
    }


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite://")
    tables = [InjuryReportFetch.__table__, InjuryReportObservation.__table__]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine, tables=tables)
        engine.dispose()


def _persist(factory, report, **kwargs):
    return persist_captured_injury_report(
        report,
        factory,
        provider="api_football",
        normalizer_version="injuries-v1",
        fetch_model=InjuryReportFetch,
        observation_model=InjuryReportObservation,
        **kwargs,
    )


def test_captured_report_is_persisted_and_exact_retry_is_idempotent(session_factory):
    report = _report()
    first = _persist(
        session_factory, report, fetch_id="captured-fetch-1", observed_at=CAPTURED_AT,
    )
    retry = _persist(
        session_factory, report, fetch_id="captured-fetch-1", observed_at=CAPTURED_AT,
    )

    assert first["status"] == "inserted"
    assert retry["status"] == "already_persisted"
    assert first["fetch_id"] == retry["fetch_id"] == "captured-fetch-1"
    assert first["payload_hash"] == retry["payload_hash"]
    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 1
        assert session.query(InjuryReportObservation).count() == 1


def test_new_capture_gets_new_identity_even_for_identical_payload(session_factory):
    first = _persist(session_factory, _report(), observed_at=CAPTURED_AT)
    second = _persist(
        session_factory,
        _report(),
        observed_at=CAPTURED_AT + dt.timedelta(seconds=1),
    )

    assert first["fetch_id"] != second["fetch_id"]
    assert first["status"] == second["status"] == "inserted"
    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 2
        assert session.query(InjuryReportObservation).count() == 2


def test_clock_is_called_once_only_when_capture_timestamp_is_missing(session_factory):
    calls = []

    def clock():
        calls.append("called")
        return CAPTURED_AT

    result = _persist(session_factory, _report(), clock=clock)

    assert calls == ["called"]
    assert result["observed_at"] == CAPTURED_AT.isoformat()


def test_explicit_timestamp_does_not_call_clock(session_factory):
    def forbidden_clock():
        raise AssertionError("clock must not be called when observed_at is supplied")

    result = _persist(
        session_factory, _report(), observed_at=CAPTURED_AT, clock=forbidden_clock,
    )
    assert result["status"] == "inserted"


@pytest.mark.parametrize("bad_timestamp", [
    dt.datetime(2026, 12, 30, 13),
    "2026-12-30T13:00:00Z",
])
def test_rejects_non_datetime_or_naive_capture_timestamp(session_factory, bad_timestamp):
    with pytest.raises(ValueError, match="timezone-aware"):
        _persist(session_factory, _report(), observed_at=bad_timestamp)


def test_batch_persists_each_scope_with_distinct_fetch_ids(session_factory):
    from app.ingest.injury_capture import persist_captured_injury_reports

    reports = [_report(), {**_report(), "league": "la_liga", "league_api_id": 140}]
    ticks = iter([
        CAPTURED_AT,
        CAPTURED_AT + dt.timedelta(seconds=1),
    ])
    results = persist_captured_injury_reports(
        reports,
        session_factory,
        provider="api_football",
        normalizer_version="injuries-v1",
        clock=lambda: next(ticks),
        fetch_model=InjuryReportFetch,
        observation_model=InjuryReportObservation,
    )

    assert [item["status"] for item in results] == ["inserted", "inserted"]
    assert results[0]["fetch_id"] != results[1]["fetch_id"]
    assert results[0]["observed_at"] != results[1]["observed_at"]
    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 2
        assert session.query(InjuryReportObservation).count() == 2


def test_batch_rejects_duplicate_scope_before_any_write(session_factory):
    from app.ingest.injury_capture import persist_captured_injury_reports

    with pytest.raises(ValueError, match="duplicate extraction scope"):
        persist_captured_injury_reports(
            [_report(), _report()],
            session_factory,
            provider="api_football",
            normalizer_version="injuries-v1",
            clock=lambda: CAPTURED_AT,
            fetch_model=InjuryReportFetch,
            observation_model=InjuryReportObservation,
        )

    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 0
        assert session.query(InjuryReportObservation).count() == 0


def test_batch_retry_reuses_returned_capture_metadata_without_duplicates(session_factory):
    from app.ingest.injury_capture import persist_captured_injury_reports

    reports = [_report(), {**_report(), "league": "la_liga", "league_api_id": 140}]
    ticks = iter([CAPTURED_AT, CAPTURED_AT + dt.timedelta(seconds=1)])
    kwargs = dict(
        provider="api_football",
        normalizer_version="injuries-v1",
        fetch_model=InjuryReportFetch,
        observation_model=InjuryReportObservation,
    )
    first = persist_captured_injury_reports(
        reports, session_factory, clock=lambda: next(ticks), **kwargs,
    )
    metadata = [
        {
            "fetch_id": item["fetch_id"],
            "observed_at": dt.datetime.fromisoformat(item["observed_at"]),
        }
        for item in first
    ]
    retry = persist_captured_injury_reports(
        reports, session_factory, capture_metadata=metadata, **kwargs,
    )

    assert [item["status"] for item in first] == ["inserted", "inserted"]
    assert [item["status"] for item in retry] == ["already_persisted", "already_persisted"]
    assert [item["fetch_id"] for item in retry] == [item["fetch_id"] for item in first]
    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 2
        assert session.query(InjuryReportObservation).count() == 2


@pytest.mark.parametrize("metadata", [
    [{"fetch_id": "only-one", "observed_at": CAPTURED_AT}],
    [
        {"fetch_id": "same", "observed_at": CAPTURED_AT},
        {"fetch_id": "same", "observed_at": CAPTURED_AT},
    ],
    [
        {"fetch_id": "one", "observed_at": CAPTURED_AT},
        {"fetch_id": "two", "observed_at": "2026-12-30T13:00:00Z"},
    ],
])
def test_batch_rejects_invalid_retry_metadata_before_any_write(session_factory, metadata):
    from app.ingest.injury_capture import persist_captured_injury_reports

    reports = [_report(), {**_report(), "league": "la_liga", "league_api_id": 140}]
    with pytest.raises(ValueError, match="capture"):
        persist_captured_injury_reports(
            reports,
            session_factory,
            provider="api_football",
            normalizer_version="injuries-v1",
            capture_metadata=metadata,
            fetch_model=InjuryReportFetch,
            observation_model=InjuryReportObservation,
        )
    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 0


def test_empty_batch_returns_empty_without_opening_a_session(session_factory):
    from app.ingest.injury_capture import persist_captured_injury_reports

    result = persist_captured_injury_reports(
        [],
        session_factory,
        provider="api_football",
        normalizer_version="injuries-v1",
        fetch_model=InjuryReportFetch,
        observation_model=InjuryReportObservation,
    )
    assert result == []


def test_batch_recovers_after_interruption_between_independent_transactions(session_factory):
    from app.ingest.injury_capture import persist_captured_injury_reports

    reports = [_report(), {**_report(), "league": "la_liga", "league_api_id": 140}]
    metadata = [
        {"fetch_id": "recoverable-batch-1", "observed_at": CAPTURED_AT},
        {
            "fetch_id": "recoverable-batch-2",
            "observed_at": CAPTURED_AT + dt.timedelta(seconds=1),
        },
    ]
    calls = []

    def interrupted_factory():
        calls.append("open")
        if len(calls) == 2:
            raise RuntimeError("simulated interruption before second transaction")
        return session_factory()

    kwargs = dict(
        provider="api_football",
        normalizer_version="injuries-v1",
        capture_metadata=metadata,
        fetch_model=InjuryReportFetch,
        observation_model=InjuryReportObservation,
    )
    with pytest.raises(RuntimeError, match="simulated interruption"):
        persist_captured_injury_reports(
            reports, interrupted_factory, **kwargs,
        )

    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 1
        assert session.query(InjuryReportObservation).count() == 1

    recovered = persist_captured_injury_reports(
        reports, session_factory, **kwargs,
    )
    assert [item["status"] for item in recovered] == [
        "already_persisted", "inserted",
    ]
    assert [item["fetch_id"] for item in recovered] == [
        "recoverable-batch-1", "recoverable-batch-2",
    ]
    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 2
        assert session.query(InjuryReportObservation).count() == 2


def test_batch_later_envelope_failure_preserves_prior_scope_commit(session_factory):
    from app.ingest.injury_capture import persist_captured_injury_reports

    first = _report()
    invalid_second = {
        **_report(),
        "league": "la_liga",
        "league_api_id": 140,
        "rows": [{**_report()["rows"][0], "status": ""}],
    }
    with pytest.raises(ValueError, match="status"):
        persist_captured_injury_reports(
            [first, invalid_second],
            session_factory,
            provider="api_football",
            normalizer_version="injuries-v1",
            clock=lambda: CAPTURED_AT,
            fetch_model=InjuryReportFetch,
            observation_model=InjuryReportObservation,
        )

    with session_factory() as session:
        assert session.query(InjuryReportFetch).count() == 1
        assert session.query(InjuryReportObservation).count() == 1
        assert session.query(InjuryReportFetch).filter_by(league="epl").count() == 1
        assert session.query(InjuryReportFetch).filter_by(league="la_liga").count() == 0
