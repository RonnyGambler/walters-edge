"""Pure SOC ShadowPrediction to analysis.v1 adapter.

The adapter is read-only and receives explicit identity and coverage evidence.
It never queries storage, providers, market data or UI.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any

from ..analysis_contract import validate_analysis_envelope

UTC = dt.timezone.utc


def _mapping(value: Any, name: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be an object")
    return value


def _utc(value: Any, name: str) -> dt.datetime:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{name} must be ISO-8601") from exc
    if not isinstance(value, dt.datetime):
        raise ValueError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        # SQLAlchemy/SQLite may round-trip timezone-aware DB values as naive UTC.
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def build_soccer_analysis_envelope(
    shadow: Mapping[str, Any],
    *,
    match: Mapping[str, Any],
    coverage: Mapping[str, Any],
    generated_at: dt.datetime | str,
) -> dict[str, Any]:
    """Build a validated, conservative envelope from explicit SOC shadow data.

    match must provide canonical_match_id, provider_ids, identity_status and
    kickoff_at. coverage must provide overall_status and domains; neither is
    inferred from feature counts. Missing evidence never becomes complete
    coverage or verified identity.
    """
    shadow = _mapping(shadow, "shadow")
    match = _mapping(match, "match")
    coverage = _mapping(coverage, "coverage")
    prediction = _mapping(shadow.get("prediction"), "shadow.prediction")
    feature_snapshot = _mapping(shadow.get("feature_snapshot"), "shadow.feature_snapshot")
    source_snapshot = _mapping(shadow.get("source_snapshot"), "shadow.source_snapshot")

    required_shadow = ("id", "sport", "market", "engine_version",
                       "feature_cutoff", "predicted_at")
    missing = [key for key in required_shadow if shadow.get(key) is None]
    if missing:
        raise ValueError("shadow missing required fields: " + ", ".join(missing))
    if shadow["sport"] != "SOC" or shadow["market"] != "1x2":
        raise ValueError("adapter accepts only SOC 1x2 shadow predictions")

    required_match = ("canonical_match_id", "provider_ids", "identity_status", "kickoff_at")
    missing = [key for key in required_match if key not in match]
    if missing:
        raise ValueError("match missing required fields: " + ", ".join(missing))
    if not isinstance(match["provider_ids"], list):
        raise ValueError("match.provider_ids must be a list")
    if match["identity_status"] == "verified" and not match["provider_ids"]:
        raise ValueError("verified match identity requires provider_ids")
    if "overall_status" not in coverage or "domains" not in coverage:
        raise ValueError("coverage requires explicit overall_status and domains")
    if not isinstance(coverage["domains"], list) or not coverage["domains"]:
        raise ValueError("coverage.domains must be a non-empty list")
    for index, domain in enumerate(coverage["domains"]):
        domain = _mapping(domain, f"coverage.domains[{index}]")
        if not isinstance(domain.get("name"), str) or not domain["name"].strip():
            raise ValueError("coverage domain requires a name")
        if domain.get("status") not in {"complete", "partial", "unknown", "failed"}:
            raise ValueError("coverage domain has invalid status")
    if coverage["overall_status"] == "complete" and any(
        domain["status"] != "complete" for domain in coverage["domains"]
    ):
        raise ValueError("complete coverage cannot contain incomplete domains")

    cutoff = _utc(shadow["feature_cutoff"], "feature_cutoff")
    predicted = _utc(shadow["predicted_at"], "predicted_at")
    kickoff = _utc(match["kickoff_at"], "kickoff_at")
    generated = _utc(generated_at, "generated_at")
    if generated < predicted:
        raise ValueError("generated_at cannot precede predicted_at")
    temporal_ok = cutoff < kickoff and cutoff <= predicted < kickoff

    probability_keys = (("home", "home_win"), ("draw", "draw"), ("away", "away_win"))
    outcomes = []
    for label, key in probability_keys:
        value = prediction.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"shadow prediction missing numeric {key}")
        outcomes.append({"label": label, "value": float(value)})

    identity_status = match["identity_status"]
    coverage_status = coverage["overall_status"]
    if not temporal_ok or identity_status in {"conflict", "unresolved"} or coverage_status == "failed":
        status = "abstained"
    elif identity_status == "verified" and coverage_status == "complete":
        status = "available"
    else:
        status = "provisional"

    reasons = []
    if identity_status != "verified":
        reasons.append("match_identity_not_verified")
    if not temporal_ok:
        reasons.append("temporal_integrity_failed")
    if coverage_status != "complete":
        reasons.append("coverage_not_complete")

    engine_version = str(shadow["engine_version"])
    envelope = {
        "contract_version": "analysis.v1",
        "analysis_id": f"soc-shadow-{shadow['id']}-{engine_version}",
        "match": {
            "canonical_match_id": match["canonical_match_id"],
            "provider_ids": list(match["provider_ids"]),
            "identity_status": identity_status,
        },
        "sport": "SOC",
        "analysis_status": status,
        "decision": {
            "status": status,
            "reason_codes": reasons,
            "execution_mode": "shadow",
        },
        "model": {
            "engine_family": "soccer_xg_poisson",
            "engine_version": engine_version,
            "execution_mode": "shadow",
            "calibration_status": "unknown",
            "calibration_version": None,
            "calibration_scope": None,
            "domain_status": "unknown",
        },
        "temporal": {
            "feature_cutoff": cutoff,
            "predicted_at": predicted,
            "kickoff_at": kickoff,
            "temporal_integrity": temporal_ok,
        },
        "coverage": {
            "overall_status": coverage_status,
            "domains": list(coverage["domains"]),
        },
        "estimates": [{
            "market_key": "1x2",
            "measure": "probability",
            "outcomes": outcomes,
            "exhaustive": True,
            "calibration_status": "unknown",
            "source_engine_version": engine_version,
        }],
        "context": [],
        "market": {"status": "missing"},
        "uncertainty": {"method": "not_available", "intervals": []},
        "evaluation": {"status": "not_run", "sample_size": None},
        "generated_at": generated,
        "provenance": {
            "shadow_prediction_id": shadow["id"],
            "feature_snapshot": dict(feature_snapshot),
            "source_snapshot": dict(source_snapshot),
            "market_snapshot": shadow.get("market_snapshot"),
        },
    }
    validate_analysis_envelope(envelope)
    return envelope



def shadow_prediction_record_to_mapping(record: Any) -> dict[str, Any]:
    """Project the persisted ShadowPrediction columns without querying the DB.

    This explicit projection mirrors the current ORM model. Match identity and
    coverage remain separate caller-supplied evidence and are never guessed from
    Match.ext_id, fixture_id, league names or snapshot counts.
    """
    fields = (
        "id", "sport", "market", "engine_version", "feature_cutoff",
        "predicted_at", "prediction", "feature_snapshot", "source_snapshot",
        "market_snapshot",
    )
    missing = [field for field in fields if not hasattr(record, field)]
    if missing:
        raise ValueError("ShadowPrediction record missing fields: " + ", ".join(missing))
    return {field: getattr(record, field) for field in fields}
