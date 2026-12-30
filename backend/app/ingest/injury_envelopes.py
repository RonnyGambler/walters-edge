"""Pure, offline contract for append-only injury extraction envelopes.

No provider calls, clock reads, persistence, or database dependencies live here.
The caller owns fetch_id and observed_at so a persistence retry can reuse both.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Mapping

COVERAGE_STATUSES = frozenset({
    "complete", "partial", "empty_unknown", "not_covered", "provider_error",
})


def _canonical_json(value) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    )


def _sha256(value) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _required_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _provider_id(value, label: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{label} must be a positive provider ID")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError(f"{label} must be a positive provider ID")
        return str(value)
    value = value.strip()
    if not value or not value.isascii() or not value.isdecimal() or int(value) <= 0:
        raise ValueError(f"{label} must be a positive provider ID")
    return str(int(value))


def _utc_timestamp(value) -> str:
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("observed_at must be a timezone-aware datetime")
    return value.astimezone(dt.timezone.utc).isoformat()


def _row_payload(row: Mapping) -> dict:
    if not isinstance(row, Mapping):
        raise ValueError("injury observation must be an object")
    player_id = _provider_id(row.get("player_api_id"), "player_api_id")
    team_id = _provider_id(row.get("team_api_id"), "team_api_id")
    fixture_id = _provider_id(row.get("fixture_api_id"), "fixture_api_id", nullable=True)
    status_raw = row.get("status_raw")
    reason_raw = row.get("reason_raw")
    if status_raw is not None and not isinstance(status_raw, str):
        raise ValueError("status_raw must be a string or null")
    if reason_raw is not None and not isinstance(reason_raw, str):
        raise ValueError("reason_raw must be a string or null")
    status = _required_text(row.get("status"), "status")
    return {
        "provider_player_id": player_id,
        "provider_team_id": team_id,
        "provider_fixture_id": fixture_id,
        "status_raw": status_raw,
        "reason_raw": reason_raw,
        "status_normalized": status,
    }


def build_injury_fetch_envelope(
    report: Mapping,
    *,
    fetch_id: str,
    observed_at: dt.datetime,
    provider: str,
    normalizer_version: str,
) -> dict:
    """Validate and freeze one scoped report into a deterministic write envelope.

    Reusing fetch_id + observed_at on DB retry produces the same envelope.
    A new real provider query must receive a new fetch_id and observed_at.
    """
    if not isinstance(report, Mapping):
        raise ValueError("report must be an object")
    fetch_id = _required_text(fetch_id, "fetch_id")
    provider = _required_text(provider, "provider")
    normalizer_version = _required_text(normalizer_version, "normalizer_version")
    observed_at_utc = _utc_timestamp(observed_at)

    sport = _required_text(report.get("sport"), "sport").upper()
    league = _required_text(report.get("league"), "league")
    league_api_id = _provider_id(report.get("league_api_id"), "league_api_id")
    season = report.get("season")
    if isinstance(season, bool) or not isinstance(season, int) or season <= 0:
        raise ValueError("season must be a positive integer")
    query_date = report.get("query_date")
    if not isinstance(query_date, str):
        raise ValueError("query_date must be an ISO date")
    try:
        parsed_date = dt.date.fromisoformat(query_date)
    except ValueError as exc:
        raise ValueError("query_date must be an ISO date") from exc
    if parsed_date.isoformat() != query_date:
        raise ValueError("query_date must use YYYY-MM-DD format")

    coverage = report.get("coverage_status")
    if not isinstance(coverage, str) or coverage not in COVERAGE_STATUSES:
        raise ValueError("unsupported coverage_status")
    coverage_evidence_ref = report.get("coverage_evidence_ref")
    error_code = report.get("error_code")
    if coverage == "provider_error":
        if not isinstance(error_code, str) or not error_code or not error_code.isascii():
            raise ValueError("provider_error requires a sanitized error_code")
        if not all(char.isupper() or char.isdigit() or char == "_" for char in error_code):
            raise ValueError("error_code must contain only uppercase ASCII letters, digits, and underscores")
        if len(error_code) > 40:
            raise ValueError("error_code is too long")
    elif error_code is not None:
        raise ValueError("error_code is only valid for provider_error")
    if coverage == "complete":
        coverage_evidence_ref = _required_text(
            coverage_evidence_ref, "coverage_evidence_ref",
        )
    elif coverage_evidence_ref is not None:
        coverage_evidence_ref = _required_text(
            coverage_evidence_ref, "coverage_evidence_ref",
        )
    source_rows = report.get("rows")
    if not isinstance(source_rows, list):
        raise ValueError("report rows must be a list")
    result_count = report.get("result_count")
    if coverage == "provider_error" or coverage == "not_covered":
        if result_count is not None or source_rows:
            raise ValueError("error/not-covered reports must have null count and no rows")
    elif not isinstance(result_count, int) or isinstance(result_count, bool) or result_count != len(source_rows):
        raise ValueError("result_count must equal the number of source rows")
    if coverage == "empty_unknown" and result_count != 0:
        raise ValueError("empty_unknown requires result_count=0")
    if coverage == "partial" and result_count == 0:
        raise ValueError("partial requires at least one source row")

    rows_by_identity = {}
    player_team = {}
    for source_row in source_rows:
        row = _row_payload(source_row)
        player_id = row["provider_player_id"]
        team_id = row["provider_team_id"]
        fixture_id = row["provider_fixture_id"]
        previous_team = player_team.setdefault(player_id, team_id)
        if previous_team != team_id:
            raise ValueError("one provider player ID is assigned to multiple teams in one fetch")
        row_hash = _sha256(row)
        identity = (player_id, team_id, fixture_id)
        existing = rows_by_identity.get(identity)
        if existing is not None and existing["payload_hash"] != row_hash:
            raise ValueError("conflicting duplicate provider player/team/fixture identity in one fetch")
        rows_by_identity[identity] = {**row, "payload_hash": row_hash}

    observations = [
        rows_by_identity[key]
        for key in sorted(rows_by_identity, key=lambda item: tuple("" if part is None else str(part) for part in item))
    ]
    fetch_scope = {
        "sport": sport,
        "league": league,
        "provider_league_id": league_api_id,
        "season": season,
        "query_date": query_date,
    }
    fetch_payload = {
        **fetch_scope,
        "provider": provider,
        "coverage_status": coverage,
        "coverage_evidence_ref": coverage_evidence_ref,
        "error_code": error_code,
        "result_count": result_count,
        "normalizer_version": normalizer_version,
        "observations": observations,
    }
    return {
        "fetch_id": fetch_id,
        **fetch_scope,
        "provider": provider,
        "observed_at": observed_at_utc,
        "coverage_status": coverage,
        "coverage_evidence_ref": coverage_evidence_ref,
        "error_code": error_code,
        "result_count": result_count,
        "normalizer_version": normalizer_version,
        "payload_hash": _sha256(fetch_payload),
        "observations": observations,
    }
