"""Transactional append-only persistence for normalized bookmaker odds observations.

This module is deliberately not wired into provider ingestion or Top5. The caller
owns the Session transaction; this function uses a SAVEPOINT so a failed batch
cannot leave a snapshot without its complete set of observations.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...models import OddsMarketSnapshot, PersistedOddsObservation
from .observation_views import ExecutableMarket


class OddsPersistenceError(ValueError):
    """Input cannot be safely represented in the canonical odds ledger."""


class OddsSnapshotConflict(OddsPersistenceError):
    """An existing snapshot identity has a different observation set."""


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise OddsPersistenceError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _decimal(value: object, field: str, *, minimum: Decimal | None = None) -> Decimal:
    if isinstance(value, bool):
        raise OddsPersistenceError(f"{field} must be numeric")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise OddsPersistenceError(f"{field} must be numeric") from None
    if not result.is_finite() or (minimum is not None and result <= minimum):
        raise OddsPersistenceError(f"{field} is outside the allowed range")
    return result


def _line_key(line: Decimal | None) -> str:
    if line is None:
        return "__NULL__"
    normalized = line.normalize()
    return format(normalized, "f")


def _fingerprint(market: ExecutableMarket, outcome: str, price: Decimal, line: Decimal | None) -> str:
    payload = {
        "provider": market.provider,
        "provider_event_id": market.provider_event_id,
        "bookmaker_key": market.bookmaker_key,
        "market_key": market.market_key,
        "period": market.period,
        "observed_at": _aware_utc(market.observed_at, "observed_at").isoformat(),
        "raw_payload_hash": market.raw_payload_hash,
        "normalizer_version": market.normalizer_version,
        "outcome_key": outcome,
        "line": _line_key(line),
        "odds_decimal": format(price.normalize(), "f"),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def _validate_market(market: ExecutableMarket) -> list[tuple[str, Decimal, Decimal | None, str]]:
    required = {
        "provider": market.provider,
        "provider_event_id": market.provider_event_id,
        "bookmaker_key": market.bookmaker_key,
        "market_key": market.market_key,
        "period": market.period,
        "normalizer_version": market.normalizer_version,
    }
    for name, value in required.items():
        if not isinstance(value, str) or not value.strip():
            raise OddsPersistenceError(f"{name} is required; unknown bookmaker identity is quarantined")
    if (
        not isinstance(market.raw_payload_hash, str)
        or len(market.raw_payload_hash) != 64
        or any(c not in "0123456789abcdef" for c in market.raw_payload_hash.lower())
    ):
        raise OddsPersistenceError("raw_payload_hash must be a SHA-256 hex digest")
    _aware_utc(market.observed_at, "observed_at")
    _aware_utc(market.received_at, "received_at")
    if not market.outcomes:
        raise OddsPersistenceError("snapshot must contain at least one outcome")

    rows = []
    seen: set[tuple[str, str]] = set()
    for outcome, raw_price, raw_line in market.outcomes:
        if not isinstance(outcome, str) or not outcome.strip():
            raise OddsPersistenceError("outcome_key is required")
        price = _decimal(raw_price, "odds_decimal", minimum=Decimal("1"))
        line = None if raw_line is None else _decimal(raw_line, "line")
        line_key = _line_key(line)
        identity = (outcome, line_key)
        if identity in seen:
            raise OddsPersistenceError("duplicate outcome/line in snapshot")
        seen.add(identity)
        rows.append((outcome, price, line, line_key))
    return rows


def persist_executable_market(session: Session, market: ExecutableMarket) -> tuple[OddsMarketSnapshot, bool]:
    """Persist one complete executable bookmaker market atomically.

    Returns (snapshot, created). Repeated identical writes return the existing
    immutable snapshot. A conflicting or incomplete historical row set fails
    closed. The caller must commit/rollback its surrounding transaction.
    """
    rows = _validate_market(market)
    observed_at = _aware_utc(market.observed_at, "observed_at")
    received_at = _aware_utc(market.received_at, "received_at")
    identity = {
        "provider": market.provider,
        "provider_event_id": market.provider_event_id,
        "bookmaker_key": market.bookmaker_key,
        "market_key": market.market_key,
        "period": market.period,
        "observed_at": observed_at,
        "raw_payload_hash": market.raw_payload_hash,
        "normalizer_version": market.normalizer_version,
    }

    with session.begin_nested():
        existing = session.scalar(
            select(OddsMarketSnapshot).filter_by(**identity)
        )
        created = existing is None
        if created:
            parent_savepoint = session.begin_nested()
            try:
                snapshot = OddsMarketSnapshot(
                    **identity,
                    bookmaker_title=market.bookmaker_title,
                    received_at=received_at,
                )
                session.add(snapshot)
                session.flush()
                parent_savepoint.commit()
            except IntegrityError:
                parent_savepoint.rollback()
                # A concurrent writer may have won the same unique identity.
                existing = session.scalar(select(OddsMarketSnapshot).filter_by(**identity))
                if existing is None:
                    raise
                snapshot = existing
                created = False
        else:
            snapshot = existing

        expected = {
            (outcome, line_key): (price, _fingerprint(market, outcome, price, line))
            for outcome, price, line, line_key in rows
        }
        stored = session.scalars(
            select(PersistedOddsObservation).where(
                PersistedOddsObservation.snapshot_id == snapshot.id
            )
        ).all()
        if stored:
            actual = {
                (row.outcome_key, row.line_key): (
                    Decimal(row.odds_decimal),
                    row.observation_fingerprint,
                )
                for row in stored
            }
            if actual != expected:
                raise OddsSnapshotConflict("existing snapshot has a different outcome set")
            return snapshot, False
        if not created:
            raise OddsSnapshotConflict("existing snapshot has no persisted observations")

        for outcome, price, line, line_key in rows:
            session.add(PersistedOddsObservation(
                snapshot_id=snapshot.id,
                outcome_key=outcome,
                outcome_name=outcome,
                line=line,
                line_key=line_key,
                odds_decimal=price,
                observation_fingerprint=_fingerprint(market, outcome, price, line),
            ))
        session.flush()
        return snapshot, True
