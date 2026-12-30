"""Offline orchestration boundary for already-captured injury reports.

This module never calls a provider or reads a network resource. The caller must
supply a report that has already been acquired (normally from a fixture in tests).
It assigns extraction identity/time once, builds the immutable envelope and
delegates transactional persistence with retry.
"""
from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from .injury_envelopes import build_injury_fetch_envelope
from .injury_persistence import persist_injury_fetch_envelope_with_retry


UTC = dt.timezone.utc


def persist_captured_injury_report(
    report: Mapping[str, Any],
    session_factory,
    *,
    provider: str,
    normalizer_version: str,
    fetch_id: str | None = None,
    observed_at: dt.datetime | None = None,
    clock: Callable[[], dt.datetime] | None = None,
    fetch_model,
    observation_model,
) -> dict[str, Any]:
    """Persist one already-acquired report without performing provider I/O.

    The generated fetch_id and observed_at belong to this acquisition attempt.
    To retry the same captured response after an application-level retry, pass
    the original fetch_id and observed_at again. Calling this function for a
    new acquisition without those values creates a new immutable fetch identity.

    A supplied clock is invoked exactly once and only when observed_at is absent.
    The report is never mutated. No commit, scheduler, provider, or live-model
    wiring is introduced here.
    """
    if not isinstance(report, Mapping):
        raise ValueError("report must be a mapping")
    if fetch_id is None:
        fetch_id = uuid.uuid4().hex
    if not isinstance(fetch_id, str) or not fetch_id.strip():
        raise ValueError("fetch_id must be a non-empty string")
    if observed_at is None:
        now = clock() if clock is not None else dt.datetime.now(UTC)
        observed_at = now
    if not isinstance(observed_at, dt.datetime) or observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("observed_at must be a timezone-aware datetime")

    envelope = build_injury_fetch_envelope(
        report,
        fetch_id=fetch_id,
        observed_at=observed_at,
        provider=provider,
        normalizer_version=normalizer_version,
    )
    result = persist_injury_fetch_envelope_with_retry(
        session_factory,
        envelope,
        fetch_model=fetch_model,
        observation_model=observation_model,
    )
    return {
        **result,
        "payload_hash": envelope["payload_hash"],
        "observed_at": envelope["observed_at"],
    }


def persist_captured_injury_reports(
    reports,
    session_factory,
    *,
    provider: str,
    normalizer_version: str,
    capture_metadata: list[Mapping[str, Any]] | None = None,
    clock: Callable[[], dt.datetime] | None = None,
    fetch_model,
    observation_model,
) -> list[dict[str, Any]]:
    """Persist pre-captured scopes independently, with replay-safe identities.

    Pass the returned fetch_id/observed_at pairs as capture_metadata when
    retrying this same batch after an application-level interruption. A new
    acquisition must omit or replace that metadata and receives new identities.
    """
    if not isinstance(reports, list):
        raise ValueError("reports must be a list")
    if capture_metadata is not None:
        if not isinstance(capture_metadata, list) or len(capture_metadata) != len(reports):
            raise ValueError("capture_metadata must match the reports list")
    seen_scopes = set()
    seen_fetch_ids = set()
    validated_metadata = []
    for index, report in enumerate(reports):
        if not isinstance(report, Mapping):
            raise ValueError("every report must be a mapping")
        scope = (
            report.get("sport"),
            report.get("league_api_id"),
            report.get("season"),
            report.get("query_date"),
        )
        sport, league_api_id, season, query_date = scope
        if (
            not isinstance(sport, str) or not sport.strip()
            or isinstance(league_api_id, bool) or not isinstance(league_api_id, int) or league_api_id <= 0
            or isinstance(season, bool) or not isinstance(season, int) or season <= 0
            or not isinstance(query_date, str) or not query_date.strip()
        ):
            raise ValueError("every report must contain a valid complete extraction scope")
        if scope in seen_scopes:
            raise ValueError("duplicate extraction scope in report batch")
        seen_scopes.add(scope)

        if capture_metadata is None:
            validated_metadata.append(None)
            continue
        metadata = capture_metadata[index]
        if not isinstance(metadata, Mapping):
            raise ValueError("each capture metadata entry must be a mapping")
        fetch_id = metadata.get("fetch_id")
        observed_at = metadata.get("observed_at")
        if not isinstance(fetch_id, str) or not fetch_id.strip():
            raise ValueError("capture metadata fetch_id must be a non-empty string")
        if fetch_id in seen_fetch_ids:
            raise ValueError("capture metadata fetch_ids must be unique")
        if (
            not isinstance(observed_at, dt.datetime)
            or observed_at.tzinfo is None
            or observed_at.utcoffset() is None
        ):
            raise ValueError("capture metadata observed_at must be a timezone-aware datetime")
        seen_fetch_ids.add(fetch_id)
        validated_metadata.append({"fetch_id": fetch_id, "observed_at": observed_at})

    results = []
    for report, metadata in zip(reports, validated_metadata):
        kwargs = metadata or {}
        results.append(
            persist_captured_injury_report(
                report,
                session_factory,
                provider=provider,
                normalizer_version=normalizer_version,
                clock=clock if metadata is None else None,
                fetch_model=fetch_model,
                observation_model=observation_model,
                **kwargs,
            )
        )
    return results
