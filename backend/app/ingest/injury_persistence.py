"""Transactional persistence boundary for append-only injury envelopes.

This module deliberately defines no ORM tables or migrations. The caller supplies
SQLAlchemy model classes implementing the documented fetch/observation fields.
The caller owns the outer transaction and commit; this function only flushes
inside a savepoint so a failed pair of writes cannot leave a partial fetch.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy.exc import IntegrityError


_FETCH_FIELDS = (
    "sport",
    "league",
    "provider_league_id",
    "season",
    "query_date",
    "provider",
    "coverage_status",
    "coverage_evidence_ref",
    "error_code",
    "result_count",
    "normalizer_version",
    "payload_hash",
)


def _aware_utc(value: Any) -> dt.datetime:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("envelope observed_at must be an ISO timestamp") from exc
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("envelope observed_at must be timezone-aware")
    return value.astimezone(dt.timezone.utc)


def _stored_utc(value: Any) -> dt.datetime:
    """Normalize SQLite's timezone-naive round-trip as UTC for comparisons."""
    if not isinstance(value, dt.datetime):
        raise ValueError("stored observed_at must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _fetch_values(envelope: dict) -> dict:
    if not isinstance(envelope, dict):
        raise ValueError("envelope must be an object")
    fetch_id = envelope.get("fetch_id")
    if not isinstance(fetch_id, str) or not fetch_id.strip():
        raise ValueError("envelope fetch_id must be non-empty")
    values = {field: envelope.get(field) for field in _FETCH_FIELDS}
    values.update(fetch_id=fetch_id, observed_at=_aware_utc(envelope.get("observed_at")))
    for field in ("sport", "league", "provider", "coverage_status", "normalizer_version", "payload_hash"):
        if not isinstance(values[field], str) or not values[field].strip():
            raise ValueError(f"envelope {field} must be non-empty")
    if not isinstance(envelope.get("observations"), list):
        raise ValueError("envelope observations must be a list")
    return values


def _observation_values(fetch_id: str, observation: dict) -> dict:
    if not isinstance(observation, dict):
        raise ValueError("envelope observation must be an object")
    required = (
        "provider_player_id",
        "provider_team_id",
        "provider_fixture_id",
        "status_raw",
        "reason_raw",
        "status_normalized",
        "payload_hash",
    )
    values = {field: observation.get(field) for field in required}
    for field in ("provider_player_id", "provider_team_id", "status_normalized", "payload_hash"):
        if not isinstance(values[field], str) or not values[field].strip():
            raise ValueError(f"observation {field} must be non-empty")
    for field in ("status_raw", "reason_raw"):
        if values[field] is not None and not isinstance(values[field], str):
            raise ValueError(f"observation {field} must be a string or null")
    fixture_id = values["provider_fixture_id"]
    if fixture_id is not None and (not isinstance(fixture_id, str) or not fixture_id.strip()):
        raise ValueError("observation provider_fixture_id must be a non-empty string or null")
    values["fetch_id"] = fetch_id
    return values


def _same_fetch(existing: Any, expected: dict) -> bool:
    for field in _FETCH_FIELDS:
        if getattr(existing, field) != expected[field]:
            return False
    return _stored_utc(getattr(existing, "observed_at")) == expected["observed_at"]


def _observation_key(row: Any) -> tuple:
    return (
        getattr(row, "provider_player_id"),
        getattr(row, "provider_team_id"),
        getattr(row, "provider_fixture_id"),
        getattr(row, "status_raw"),
        getattr(row, "reason_raw"),
        getattr(row, "status_normalized"),
        getattr(row, "payload_hash"),
    )


def persist_injury_fetch_envelope(
    session,
    envelope: dict,
    *,
    fetch_model,
    observation_model,
) -> dict:
    """Persist one fetch and its observations atomically within a savepoint.

    Required fetch columns: fetch_id, all _FETCH_FIELDS, observed_at.
    Required observation columns: fetch_id, provider_player_id, provider_team_id,
    provider_fixture_id, status_raw, reason_raw, status_normalized, payload_hash.

    Reusing a fetch_id is idempotent only when the complete immutable header and
    observation set match. A conflicting retry raises ValueError. No commit is
    performed: the caller controls the surrounding transaction.
    """
    fetch_values = _fetch_values(envelope)
    fetch_id = fetch_values["fetch_id"]
    observations = [
        _observation_values(fetch_id, item)
        for item in envelope["observations"]
    ]
    expected_rows = [
        tuple(values[field] for field in (
            "provider_player_id", "provider_team_id", "provider_fixture_id",
            "status_raw", "reason_raw", "status_normalized", "payload_hash",
        ))
        for values in observations
    ]
    expected_rows.sort(key=lambda row: tuple("" if value is None else str(value) for value in row))

    # Savepoint covers the fetch row and every child row. The outer transaction
    # remains owned by the caller and may still be rolled back as a whole.
    with session.begin_nested():
        existing = session.query(fetch_model).filter_by(fetch_id=fetch_id).one_or_none()
        if existing is not None:
            if not _same_fetch(existing, fetch_values):
                raise ValueError("fetch_id already exists with different immutable content")
            stored_rows = session.query(observation_model).filter_by(fetch_id=fetch_id).all()
            actual_rows = [_observation_key(row) for row in stored_rows]
            actual_rows.sort(key=lambda row: tuple("" if value is None else str(value) for value in row))
            if actual_rows != expected_rows:
                raise ValueError("existing fetch observations do not match the retry envelope")
            return {
                "status": "already_persisted",
                "fetch_id": fetch_id,
                "observation_count": len(expected_rows),
            }

        session.add(fetch_model(**fetch_values))
        session.flush()
        for values in observations:
            session.add(observation_model(**values))
        session.flush()

    return {
        "status": "inserted",
        "fetch_id": fetch_id,
        "observation_count": len(expected_rows),
    }



def persist_injury_fetch_envelope_with_retry(
    session_factory,
    envelope: dict,
    *,
    fetch_model,
    observation_model,
) -> dict:
    """Persist in a fresh transaction and resolve a unique race by rereading.

    The first failed transaction is always closed/rolled back before a new
    session is opened. An IntegrityError is considered an idempotent race only
    when the fetch header now exists and the complete immutable header plus
    observation set match. Unrelated integrity failures are re-raised unchanged.
    """
    try:
        with session_factory() as session:
            with session.begin():
                return persist_injury_fetch_envelope(
                    session,
                    envelope,
                    fetch_model=fetch_model,
                    observation_model=observation_model,
                )
    except IntegrityError as conflict:
        fetch_id = _fetch_values(envelope)["fetch_id"]
        with session_factory() as session:
            with session.begin():
                existing = (
                    session.query(fetch_model)
                    .filter_by(fetch_id=fetch_id)
                    .one_or_none()
                )
                if existing is None:
                    raise conflict
                return persist_injury_fetch_envelope(
                    session,
                    envelope,
                    fetch_model=fetch_model,
                    observation_model=observation_model,
                )
