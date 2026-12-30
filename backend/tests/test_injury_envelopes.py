"""Offline tests for deterministic append-only injury fetch envelopes."""
import datetime as dt

import pytest

from app.ingest.injury_envelopes import build_injury_fetch_envelope


UTC = dt.timezone.utc
OBSERVED_AT = dt.datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def _report(rows=None, coverage="partial"):
    rows = rows if rows is not None else [{
        "player_api_id": 8123,
        "team_api_id": 39,
        "fixture_api_id": None,
        "status_raw": "Questionable",
        "reason_raw": "Ankle",
        "status": "questionable",
    }]
    return {
        "sport": "SOC",
        "league": "epl",
        "league_api_id": 39,
        "season": 2026,
        "query_date": "2026-12-30",
        "coverage_status": coverage,
        "coverage_evidence_ref": "synthetic:provider-contract-exhaustive" if coverage == "complete" else None,
        "result_count": len(rows) if coverage not in {"provider_error", "not_covered"} else None,
        "rows": rows,
        "error_code": "SOURCE_ERROR" if coverage == "provider_error" else None,
    }


def _build(report=None, fetch_id="fetch-1", observed_at=OBSERVED_AT):
    return build_injury_fetch_envelope(
        report or _report(),
        fetch_id=fetch_id,
        observed_at=observed_at,
        provider="api_football",
        normalizer_version="injuries-v1",
    )


def test_retry_reusing_fetch_id_and_observed_at_is_deterministic():
    first = _build()
    retry = _build()
    assert retry == first
    assert retry["fetch_id"] == "fetch-1"
    assert retry["observed_at"] == "2026-12-30T12:00:00+00:00"


def test_new_fetch_id_records_new_query_without_changing_payload_hash():
    first = _build(fetch_id="fetch-1")
    second = _build(fetch_id="fetch-2", observed_at=OBSERVED_AT + dt.timedelta(minutes=5))
    assert first["fetch_id"] != second["fetch_id"]
    assert first["observed_at"] != second["observed_at"]
    assert first["payload_hash"] == second["payload_hash"]


def test_correction_is_append_only_and_changes_observation_and_fetch_hash():
    original = _build()
    corrected = _report()
    corrected["rows"][0]["status_raw"] = "Out"
    corrected["rows"][0]["reason_raw"] = "Knee"
    corrected["rows"][0]["status"] = "out"
    new_version = _build(corrected, fetch_id="fetch-correction", observed_at=OBSERVED_AT + dt.timedelta(days=1))
    assert original["observations"][0]["status_normalized"] == "questionable"
    assert new_version["observations"][0]["status_normalized"] == "out"
    assert original["observations"][0]["payload_hash"] != new_version["observations"][0]["payload_hash"]
    assert original["payload_hash"] != new_version["payload_hash"]


def test_identical_duplicate_provider_identity_is_collapsed_once():
    row = _report()["rows"][0]
    envelope = _build(_report([row, dict(row)]))
    assert envelope["result_count"] == 2
    assert len(envelope["observations"]) == 1


def test_conflicting_duplicate_provider_identity_is_rejected():
    row = _report()["rows"][0]
    changed = {**row, "status": "out"}
    with pytest.raises(ValueError, match="conflicting duplicate"):
        _build(_report([row, changed]))


def test_same_player_in_two_teams_in_one_fetch_is_rejected():
    row = _report()["rows"][0]
    other_team = {**row, "team_api_id": 40}
    with pytest.raises(ValueError, match="multiple teams"):
        _build(_report([row, other_team]))


def test_null_fixture_ids_are_valid_and_part_of_deduplication_identity():
    row = _report()["rows"][0]
    envelope = _build(_report([row, dict(row)]))
    assert envelope["observations"][0]["provider_fixture_id"] is None
    assert len(envelope["observations"]) == 1


@pytest.mark.parametrize("coverage", ["empty_unknown", "complete"])
def test_empty_scopes_are_preserved_without_synthetic_observations(coverage):
    envelope = _build(_report([], coverage=coverage))
    assert envelope["result_count"] == 0
    assert envelope["observations"] == []


@pytest.mark.parametrize("coverage", ["provider_error", "not_covered"])
def test_error_and_not_covered_scopes_keep_null_count_and_no_observations(coverage):
    envelope = _build(_report([], coverage=coverage))
    assert envelope["result_count"] is None
    assert envelope["observations"] == []


def test_observed_at_must_be_timezone_aware():
    with pytest.raises(ValueError, match="timezone-aware"):
        _build(observed_at=dt.datetime(2026, 12, 30, 12, 0))


def test_provider_player_and_team_ids_must_be_positive_and_exact():
    row = _report()["rows"][0]
    with pytest.raises(ValueError, match="positive provider ID"):
        _build(_report([{**row, "player_api_id": True}]))
    with pytest.raises(ValueError, match="positive provider ID"):
        _build(_report([{**row, "team_api_id": 0}]))



def test_complete_coverage_requires_explicit_evidence_reference():
    report = _report([], coverage="complete")
    report["coverage_evidence_ref"] = None
    with pytest.raises(ValueError, match="coverage_evidence_ref"):
        _build(report)


def test_unhashable_coverage_status_is_rejected_cleanly():
    report = _report()
    report["coverage_status"] = []
    with pytest.raises(ValueError, match="unsupported coverage_status"):
        _build(report)


def test_provider_ids_reject_non_ascii_digit_characters():
    row = _report()["rows"][0]
    with pytest.raises(ValueError, match="positive provider ID"):
        _build(_report([{**row, "player_api_id": "²"}]))


def test_provider_error_requires_sanitized_error_code():
    report = _report([], coverage="provider_error")
    report["error_code"] = "HTTP 500: provider response body"
    with pytest.raises(ValueError, match="error_code"):
        _build(report)


def test_provider_error_envelope_preserves_only_safe_error_code():
    report = _report([], coverage="provider_error")
    envelope = _build(report)
    assert envelope["error_code"] == "SOURCE_ERROR"
    assert "error" not in envelope
