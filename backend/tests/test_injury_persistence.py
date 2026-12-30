"""Offline transaction tests for append-only injury envelope persistence."""
import datetime as dt

import pytest
from sqlalchemy import CheckConstraint, DateTime, Integer, String, UniqueConstraint, create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ingest.injury_envelopes import build_injury_fetch_envelope
from app.ingest.injury_persistence import (\n    persist_injury_fetch_envelope,\n    persist_injury_fetch_envelope_with_retry,\n)


class Base(DeclarativeBase):
    pass


class InjuryFetch(Base):
    __tablename__ = "test_injury_fetches"
    __table_args__ = (UniqueConstraint("fetch_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    fetch_id: Mapped[str] = mapped_column(String(80), nullable=False)
    sport: Mapped[str] = mapped_column(String(4), nullable=False)
    league: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_league_id: Mapped[str] = mapped_column(String(32), nullable=False)
    season: Mapped[int] = mapped_column(Integer, nullable=False)
    query_date: Mapped[str] = mapped_column(String(10), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(24), nullable=False)
    coverage_evidence_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    result_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    normalizer_version: Mapped[str] = mapped_column(String(40), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class InjuryObservation(Base):
    __tablename__ = "test_injury_observations"
    __table_args__ = (
        UniqueConstraint(
            "fetch_id", "provider_player_id", "provider_team_id",
            "provider_fixture_id", "payload_hash",
        ),
        CheckConstraint(
            "status_normalized IN ('out', 'questionable', 'doubtful', 'probable', 'unknown')",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fetch_id: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_player_id: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_team_id: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_fixture_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status_raw: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reason_raw: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status_normalized: Mapped[str] = mapped_column(String(24), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)


UTC = dt.timezone.utc
OBSERVED_AT = dt.datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def _envelope(fetch_id="fetch-1", observed_at=OBSERVED_AT, rows=None):
    rows = rows if rows is not None else [{
        "player_api_id": 8123,
        "team_api_id": 39,
        "fixture_api_id": None,
        "status_raw": "Questionable",
        "reason_raw": "Ankle",
        "status": "questionable",
    }]
    report = {
        "sport": "SOC",
        "league": "epl",
        "league_api_id": 39,
        "season": 2026,
        "query_date": "2026-12-30",
        "coverage_status": "partial",
        "coverage_evidence_ref": None,
        "error_code": None,
        "result_count": len(rows),
        "rows": rows,
    }
    return build_injury_fetch_envelope(
        report,
        fetch_id=fetch_id,
        observed_at=observed_at,
        provider="api_football",
        normalizer_version="injuries-v1",
    )


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # SQLite legacy transaction mode can release a SAVEPOINT as if it were
    # the outer transaction. Use explicit BEGIN so savepoint/rollback semantics
    # match PostgreSQL for this transaction-boundary test.
    @event.listens_for(engine, "connect")
    def _disable_sqlite_legacy_transaction(dbapi_connection, _connection_record):
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin_sqlite_transaction(connection):
        connection.exec_driver_sql("BEGIN")

    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _persist(session, envelope):
    return persist_injury_fetch_envelope(
        session,
        envelope,
        fetch_model=InjuryFetch,
        observation_model=InjuryObservation,
    )


def test_persist_writes_fetch_and_observations_as_one_unit(session):
    result = _persist(session, _envelope())
    assert result == {
        "status": "inserted",
        "fetch_id": "fetch-1",
        "observation_count": 1,
    }
    assert session.query(InjuryFetch).count() == 1
    assert session.query(InjuryObservation).count() == 1


def test_retry_with_same_fetch_id_is_idempotent(session):
    envelope = _envelope()
    first = _persist(session, envelope)
    session.commit()
    retry = _persist(session, envelope)
    assert first["status"] == "inserted"
    assert retry == {
        "status": "already_persisted",
        "fetch_id": "fetch-1",
        "observation_count": 1,
    }
    assert session.query(InjuryFetch).count() == 1
    assert session.query(InjuryObservation).count() == 1


def test_same_fetch_id_with_changed_content_is_rejected(session):
    _persist(session, _envelope())
    session.commit()
    corrected = _envelope(rows=[{
        "player_api_id": 8123,
        "team_api_id": 39,
        "fixture_api_id": None,
        "status_raw": "Out",
        "reason_raw": "Knee",
        "status": "out",
    }])
    with pytest.raises(ValueError, match="different immutable content"):
        _persist(session, corrected)
    assert session.query(InjuryFetch).count() == 1
    assert session.query(InjuryObservation).count() == 1


def test_new_fetch_id_appends_a_new_observation_snapshot(session):
    first = _envelope(fetch_id="fetch-1")
    second = _envelope(fetch_id="fetch-2", observed_at=OBSERVED_AT + dt.timedelta(hours=1))
    _persist(session, first)
    _persist(session, second)
    session.commit()
    assert session.query(InjuryFetch).count() == 2
    assert session.query(InjuryObservation).count() == 2


def test_outer_transaction_rollback_removes_fetch_and_observations(session):
    _persist(session, _envelope())
    session.rollback()
    assert session.query(InjuryFetch).count() == 0
    assert session.query(InjuryObservation).count() == 0


def test_observation_constraint_failure_rolls_back_fetch_and_all_children(session):
    invalid = _envelope(rows=[{
        "player_api_id": 8123,
        "team_api_id": 39,
        "fixture_api_id": None,
        "status_raw": "Unknown source status",
        "reason_raw": None,
        "status": "not-a-supported-status",
    }])
    with pytest.raises(IntegrityError):
        _persist(session, invalid)
    assert session.query(InjuryFetch).count() == 0
    assert session.query(InjuryObservation).count() == 0


@pytest.mark.parametrize("coverage", ["empty_unknown", "provider_error", "not_covered"])
def test_empty_or_failed_scope_persists_fetch_without_synthetic_observations(session, coverage):
    report = {
        "sport": "SOC",
        "league": "epl",
        "league_api_id": 39,
        "season": 2026,
        "query_date": "2026-12-30",
        "coverage_status": coverage,
        "coverage_evidence_ref": None,
        "error_code": "SOURCE_ERROR" if coverage == "provider_error" else None,
        "result_count": None if coverage in {"provider_error", "not_covered"} else 0,
        "rows": [],
    }
    envelope = build_injury_fetch_envelope(
        report,
        fetch_id=f"fetch-{coverage}",
        observed_at=OBSERVED_AT,
        provider="api_football",
        normalizer_version="injuries-v1",
    )
    result = _persist(session, envelope)
    session.commit()
    assert result["observation_count"] == 0
    stored = session.query(InjuryFetch).one()
    assert stored.error_code == ("SOURCE_ERROR" if coverage == "provider_error" else None)
    assert session.query(InjuryObservation).count() == 0


def test_nullable_fixture_id_round_trips_on_retry(session):
    envelope = _envelope()
    _persist(session, envelope)
    session.commit()
    assert _persist(session, envelope)["status"] == "already_persisted"



def test_retry_coordinator_reuses_fresh_transaction_and_confirms_exact_content(session):
    factory = sessionmaker(
        bind=session.get_bind(),
        expire_on_commit=False,
    )
    envelope = _envelope()
    inserted = persist_injury_fetch_envelope_with_retry(
        factory,
        envelope,
        fetch_model=InjuryFetch,
        observation_model=InjuryObservation,
    )
    retried = persist_injury_fetch_envelope_with_retry(
        factory,
        envelope,
        fetch_model=InjuryFetch,
        observation_model=InjuryObservation,
    )
    assert inserted["status"] == "inserted"
    assert retried["status"] == "already_persisted"
    assert session.query(InjuryFetch).count() == 1
    assert session.query(InjuryObservation).count() == 1


def test_retry_coordinator_does_not_mask_unrelated_integrity_failure(session):
    factory = sessionmaker(
        bind=session.get_bind(),
        expire_on_commit=False,
    )
    invalid = _envelope(rows=[{
        "player_api_id": 8123,
        "team_api_id": 39,
        "fixture_api_id": None,
        "status_raw": "Unknown source status",
        "reason_raw": None,
        "status": "not-a-supported-status",
    }])
    with pytest.raises(IntegrityError):
        persist_injury_fetch_envelope_with_retry(
            factory,
            invalid,
            fetch_model=InjuryFetch,
            observation_model=InjuryObservation,
        )
    assert session.query(InjuryFetch).count() == 0
    assert session.query(InjuryObservation).count() == 0
