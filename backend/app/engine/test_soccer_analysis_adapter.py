import datetime as dt

import pytest

from types import SimpleNamespace

from app.engine.soccer_analysis_adapter import (
    build_soccer_analysis_envelope,
    shadow_prediction_record_to_mapping,
)


UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
KICKOFF = CUTOFF + dt.timedelta(hours=3)


def shadow(**overrides):
    value = {
        "id": 41,
        "sport": "SOC",
        "market": "1x2",
        "engine_version": "soccer-xg-v1+poisson-v1",
        "feature_cutoff": CUTOFF,
        "predicted_at": CUTOFF + dt.timedelta(minutes=1),
        "prediction": {"home_win": 0.5, "draw": 0.25, "away_win": 0.25},
        "feature_snapshot": {"league_fixture_ids": [1, 2], "home_team_fixture_ids": [3]},
        "source_snapshot": {"provider": "api_football", "data_policy": "strict_asof"},
        "market_snapshot": None,
    }
    value.update(overrides)
    return value


def match(**overrides):
    value = {
        "canonical_match_id": 9001,
        "provider_ids": [{"provider": "api_football", "id": "777"}],
        "identity_status": "verified",
        "kickoff_at": KICKOFF,
    }
    value.update(overrides)
    return value


def coverage(**overrides):
    value = {"overall_status": "complete", "domains": [
        {"name": "team_xg", "status": "complete"},
        {"name": "league_baseline", "status": "complete"},
    ]}
    value.update(overrides)
    return value


def test_builds_available_read_only_soccer_envelope_when_all_evidence_is_explicit():
    result = build_soccer_analysis_envelope(
        shadow(), match=match(), coverage=coverage(),
        generated_at=CUTOFF + dt.timedelta(minutes=2),
    )
    assert result["analysis_status"] == "available"
    assert result["model"]["execution_mode"] == "shadow"
    assert result["model"]["calibration_status"] == "unknown"
    assert result["market"]["status"] == "missing"
    assert result["evaluation"]["status"] == "not_run"
    assert result["estimates"][0]["market_key"] == "1x2"
    assert result["provenance"]["source_snapshot"]["provider"] == "api_football"


def test_incomplete_coverage_stays_provisional_and_is_not_inferred_from_features():
    result = build_soccer_analysis_envelope(
        shadow(), match=match(), coverage=coverage(overall_status="partial"),
        generated_at=CUTOFF + dt.timedelta(minutes=2),
    )
    assert result["analysis_status"] == "provisional"
    assert "coverage_not_complete" in result["decision"]["reason_codes"]


def test_unverified_identity_cannot_be_available():
    result = build_soccer_analysis_envelope(
        shadow(), match=match(identity_status="partial"), coverage=coverage(),
        generated_at=CUTOFF + dt.timedelta(minutes=2),
    )
    assert result["analysis_status"] == "provisional"
    assert "match_identity_not_verified" in result["decision"]["reason_codes"]


def test_temporal_failure_abstains_without_rewriting_prediction_timestamps():
    late = shadow(predicted_at=KICKOFF)
    result = build_soccer_analysis_envelope(
        late, match=match(), coverage=coverage(),
        generated_at=KICKOFF + dt.timedelta(minutes=1),
    )
    assert result["analysis_status"] == "abstained"
    assert result["temporal"]["temporal_integrity"] is False
    assert result["temporal"]["predicted_at"] == KICKOFF
    assert "temporal_integrity_failed" in result["decision"]["reason_codes"]


def test_rejects_non_soccer_or_non_1x2_records():
    with pytest.raises(ValueError, match="only SOC 1x2"):
        build_soccer_analysis_envelope(
            shadow(market="total_goals"), match=match(), coverage=coverage(),
            generated_at=CUTOFF + dt.timedelta(minutes=2),
        )


def test_rejects_missing_explicit_provider_identity_and_coverage():
    with pytest.raises(ValueError, match="provider_ids"):
        build_soccer_analysis_envelope(
            shadow(), match=match(provider_ids=None), coverage=coverage(),
            generated_at=CUTOFF + dt.timedelta(minutes=2),
        )
    with pytest.raises(ValueError, match="coverage"):
        build_soccer_analysis_envelope(
            shadow(), match=match(), coverage={"domains": []},
            generated_at=CUTOFF + dt.timedelta(minutes=2),
        )


def test_rejects_invalid_probabilities_through_shared_contract():
    with pytest.raises(ValueError):
        build_soccer_analysis_envelope(
            shadow(prediction={"home_win": 0.7, "draw": 0.2, "away_win": 0.2}),
            match=match(), coverage=coverage(),
            generated_at=CUTOFF + dt.timedelta(minutes=2),
        )



def test_verified_identity_requires_at_least_one_provider_id():
    with pytest.raises(ValueError, match="requires provider_ids"):
        build_soccer_analysis_envelope(
            shadow(), match=match(provider_ids=[]), coverage=coverage(),
            generated_at=CUTOFF + dt.timedelta(minutes=2),
        )


def test_complete_coverage_cannot_contain_partial_domain():
    bad = coverage(domains=[
        {"name": "team_xg", "status": "complete"},
        {"name": "league_baseline", "status": "partial"},
    ])
    with pytest.raises(ValueError, match="incomplete domains"):
        build_soccer_analysis_envelope(
            shadow(), match=match(), coverage=bad,
            generated_at=CUTOFF + dt.timedelta(minutes=2),
        )


def test_adapter_generation_cannot_precede_shadow_prediction():
    with pytest.raises(ValueError, match="generated_at"):
        build_soccer_analysis_envelope(
            shadow(), match=match(), coverage=coverage(),
            generated_at=CUTOFF - dt.timedelta(seconds=1),
        )



def test_shadow_orm_projection_uses_only_persisted_columns_without_inference():
    record = SimpleNamespace(**shadow())
    projected = shadow_prediction_record_to_mapping(record)
    assert projected == shadow()
    assert "match" not in projected
    assert "coverage" not in projected


def test_shadow_orm_projection_rejects_incomplete_record_shape():
    with pytest.raises(ValueError, match="missing fields"):
        shadow_prediction_record_to_mapping(SimpleNamespace(id=41))
