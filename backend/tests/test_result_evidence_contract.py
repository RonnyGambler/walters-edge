"""Pure as-of result evidence contract tests; no DB or provider dependency."""
import datetime as dt
from dataclasses import FrozenInstanceError

import pytest

from app.engine.result_evidence import (
    ResultObservation,
    resolve_result_observations,
)


UTC = dt.timezone.utc
FIXTURE = "soc:fixture:123"


def _observation(
    *,
    provider="provider-a",
    product="results-v1",
    external_id="fixture-123",
    canonical_fixture_id=FIXTURE,
    captured_at=None,
    provider_published_at=None,
    status="final",
    normalized_result=(("away_score", 1), ("home_score", 2)),
    payload_hash="a" * 64,
):
    captured_at = captured_at or dt.datetime(2026, 12, 30, 20, tzinfo=UTC)
    return ResultObservation(
        provider=provider,
        product=product,
        sport="SOC",
        entity_kind="fixture",
        external_id=external_id,
        canonical_fixture_id=canonical_fixture_id,
        captured_at=captured_at,
        provider_published_at=provider_published_at,
        event_effective_at=dt.datetime(2026, 12, 30, 19, tzinfo=UTC),
        status=status,
        normalized_result=normalized_result,
        payload_hash=payload_hash,
        normalizer_version="test-v1",
    )


def _resolve(rows, *, known_at=None, fixture_id=FIXTURE):
    return resolve_result_observations(
        rows,
        expected_sport="SOC",
        canonical_fixture_id=fixture_id,
        known_at=known_at or dt.datetime(2026, 12, 31, 12, tzinfo=UTC),
    )


def test_one_final_observation_before_cutoff_resolves():
    row = _observation()
    result = _resolve([row])
    assert result.status == "resolved"
    assert result.normalized_result == row.normalized_result
    assert result.observations == (row,)


def test_observation_exactly_at_cutoff_is_excluded():
    cutoff = dt.datetime(2026, 12, 31, 12, tzinfo=UTC)
    result = _resolve([_observation(captured_at=cutoff)], known_at=cutoff)
    assert result.status == "unresolved"
    assert result.observations == ()


def test_naive_known_at_is_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        _resolve([_observation()], known_at=dt.datetime(2026, 12, 31, 12))


def test_naive_captured_at_is_rejected_at_observation_boundary():
    with pytest.raises(ValueError, match="timezone-aware"):
        _observation(captured_at=dt.datetime(2026, 12, 30, 20))


def test_observation_is_immutable():
    row = _observation()
    with pytest.raises(FrozenInstanceError):
        row.status = "scheduled"


def test_latest_version_is_selected_before_finality_filter():
    old = _observation(captured_at=dt.datetime(2026, 12, 30, 20, tzinfo=UTC))
    corrected = _observation(
        captured_at=dt.datetime(2026, 12, 31, 10, tzinfo=UTC),
        status="suspended",
        payload_hash="b" * 64,
    )
    result = _resolve([old, corrected])
    assert result.status == "unresolved"
    assert result.observations == (corrected,)


def test_provider_agreement_resolves_and_preserves_both_observations():
    first = _observation(provider="provider-a", payload_hash="a" * 64)
    second = _observation(
        provider="provider-b",
        product="feed-2",
        external_id="other-fixture-99",
        payload_hash="b" * 64,
    )
    result = _resolve([first, second])
    assert result.status == "resolved"
    assert set(result.observations) == {first, second}


def test_provider_disagreement_returns_conflict_without_precedence():
    first = _observation(provider="provider-a", payload_hash="a" * 64)
    second = _observation(
        provider="provider-b",
        product="feed-2",
        external_id="other-fixture-99",
        normalized_result=(("away_score", 2), ("home_score", 1)),
        payload_hash="b" * 64,
    )
    result = _resolve([first, second])
    assert result.status == "conflict"
    assert result.normalized_result is None
    assert set(result.observations) == {first, second}


def test_same_namespace_and_capture_time_with_different_hash_conflicts():
    first = _observation(payload_hash="a" * 64)
    second = _observation(payload_hash="b" * 64)
    result = _resolve([first, second])
    assert result.status == "conflict"


def test_missing_canonical_fixture_mapping_is_unresolved():
    row = _observation(canonical_fixture_id=None)
    result = _resolve([row])
    assert result.status == "unresolved"
    assert result.observations == ()


def test_provider_publication_time_is_not_replaced_by_capture_time():
    published = dt.datetime(2026, 12, 30, 19, 30, tzinfo=UTC)
    captured = dt.datetime(2026, 12, 30, 20, tzinfo=UTC)
    row = _observation(
        captured_at=captured,
        provider_published_at=published,
    )
    result = _resolve([row])
    assert result.status == "resolved"
    assert result.observations[0].provider_published_at == published
    assert result.observations[0].captured_at == captured


def test_exact_retry_is_deduplicated_in_resolution_lineage():
    row = _observation()
    result = _resolve([row, row])
    assert result.status == "resolved"
    assert result.observations == (row,)


def test_same_payload_hash_with_inconsistent_status_is_integrity_conflict():
    final = _observation(status="final", payload_hash="a" * 64)
    suspended = _observation(status="suspended", payload_hash="a" * 64)
    result = _resolve([final, suspended])
    assert result.status == "conflict"
    assert result.normalized_result is None


def test_wrong_sport_observation_is_not_used_for_resolution():
    row = ResultObservation(
        provider="provider-a",
        product="results-v1",
        sport="NBA",
        entity_kind="fixture",
        external_id="game-123",
        canonical_fixture_id=FIXTURE,
        captured_at=dt.datetime(2026, 12, 30, 20, tzinfo=UTC),
        status="final",
        normalized_result=(("away_points", 99), ("home_points", 101)),
        payload_hash="c" * 64,
        normalizer_version="test-v1",
    )
    result = _resolve([row])
    assert result.status == "unresolved"
    assert result.observations == ()


def test_conflict_lineage_order_is_deterministic_for_same_hash_metadata_conflict():
    first = _observation(status="final", payload_hash="a" * 64)
    second = _observation(status="suspended", payload_hash="a" * 64)

    forward = _resolve([first, second])
    reverse = _resolve([second, first])

    assert forward.status == reverse.status == "conflict"
    assert forward.reason == reverse.reason
    assert forward.observations == reverse.observations
