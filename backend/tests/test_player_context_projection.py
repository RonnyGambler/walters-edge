"""Offline safety tests for the isolated player injury projection contract."""
import datetime as dt

import pytest

from app.engine.player_context_projection import project_injury_context_for_fixture

UTC = dt.timezone.utc
KICKOFF = dt.datetime(2027, 1, 2, 20, 0, tzinfo=UTC)
CUTOFF = KICKOFF - dt.timedelta(hours=3)


def fixture():
    return {
        "sport": "SOC",
        "match_id": 77,
        "home_team_id": 10,
        "away_team_id": 20,
        "kickoff_at": KICKOFF,
        "provider_fixture_ids": {"api_football": "9001"},
    }


def report(*, observed_at=None, coverage="complete", observations=None, provider="api_football"):
    return {
        "fetch_id": "fetch-1",
        "sport": "SOC",
        "provider": provider,
        "observed_at": observed_at or CUTOFF - dt.timedelta(minutes=1),
        "coverage_status": coverage,
        "observations": observations or [],
    }


def observation(**overrides):
    row = {
        "provider_fixture_id": "9001",
        "canonical_player_id": 501,
        "canonical_team_id": 10,
        "identity_status": "verified",
        "status_normalized": "out",
        "provider_published_at": None,
    }
    row.update(overrides)
    return row


def test_projects_only_verified_pre_cutoff_fixture_team_player_evidence():
    result = project_injury_context_for_fixture(
        fixture(),
        [report(observations=[observation()])],
        feature_cutoff=CUTOFF,
    )
    assert result["status"] == "available"
    assert result["observations"] == [{
        "canonical_player_id": 501,
        "canonical_team_id": 10,
        "match_id": 77,
        "status": "out",
        "provider": "api_football",
        "fetch_id": "fetch-1",
        "observed_at": (CUTOFF - dt.timedelta(minutes=1)).isoformat(),
        "provider_published_at": None,
    }]


def test_missing_report_is_unknown_not_healthy_even_with_complete_scope():
    result = project_injury_context_for_fixture(
        fixture(), [report(coverage="complete")], feature_cutoff=CUTOFF,
    )
    assert result["status"] == "unknown"
    assert result["observations"] == []
    assert result["missing_means_healthy"] is False


def test_empty_unknown_and_provider_error_do_not_create_player_observations():
    result = project_injury_context_for_fixture(
        fixture(),
        [report(coverage="empty_unknown"), report(
            coverage="provider_error", observed_at=CUTOFF - dt.timedelta(hours=1),
        )],
        feature_cutoff=CUTOFF,
    )
    assert result["status"] == "unknown"
    assert result["observations"] == []


def test_partial_scope_keeps_evidence_but_marks_projection_provisional():
    result = project_injury_context_for_fixture(
        fixture(),
        [report(coverage="partial", observations=[observation()])],
        feature_cutoff=CUTOFF,
    )
    assert result["status"] == "provisional"
    assert len(result["observations"]) == 1


def test_report_observed_at_cutoff_or_later_is_excluded():
    result = project_injury_context_for_fixture(
        fixture(),
        [report(observed_at=CUTOFF, observations=[observation()])],
        feature_cutoff=CUTOFF,
    )
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["report_observed_at_or_after_cutoff"]


def test_provider_publication_at_or_after_cutoff_is_excluded():
    result = project_injury_context_for_fixture(
        fixture(),
        [report(observations=[observation(provider_published_at=CUTOFF)])],
        feature_cutoff=CUTOFF,
    )
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["published_at_or_after_cutoff"]


def test_unverified_identity_wrong_fixture_and_wrong_team_are_rejected():
    result = project_injury_context_for_fixture(
        fixture(),
        [report(observations=[
            observation(identity_status="unresolved"),
            observation(provider_fixture_id="9002", canonical_player_id=502),
            observation(canonical_player_id=503, canonical_team_id=99),
        ])],
        feature_cutoff=CUTOFF,
    )
    assert result["status"] == "unknown"
    assert set(result["rejection_reasons"]) == {
        "identity_unverified", "fixture_unmapped", "team_mismatch",
    }


def test_conflicting_statuses_for_same_canonical_player_are_not_silently_overwritten():
    result = project_injury_context_for_fixture(
        fixture(),
        [
            report(observations=[observation()]),
            report(
                observed_at=CUTOFF - dt.timedelta(minutes=2),
                observations=[observation(status_normalized="probable")],
            ),
        ],
        feature_cutoff=CUTOFF,
    )
    assert result["status"] == "conflict"
    assert result["observations"][0]["status"] == "conflict"
    assert len(result["observations"][0]["evidence"]) == 2


def test_duplicate_same_status_keeps_latest_pre_cutoff_observation():
    later = CUTOFF - dt.timedelta(minutes=1)
    earlier = CUTOFF - dt.timedelta(minutes=2)
    result = project_injury_context_for_fixture(
        fixture(),
        [
            report(observed_at=earlier, observations=[observation()]),
            report(observed_at=later, observations=[observation()]),
        ],
        feature_cutoff=CUTOFF,
    )
    assert result["status"] == "available"
    assert result["observations"][0]["observed_at"] == later.isoformat()


def test_feature_cutoff_must_be_before_kickoff_and_timezone_aware():
    with pytest.raises(ValueError, match="strictly before kickoff"):
        project_injury_context_for_fixture(fixture(), [], feature_cutoff=KICKOFF)
    with pytest.raises(ValueError, match="timezone-aware"):
        project_injury_context_for_fixture(fixture(), [], feature_cutoff=dt.datetime(2027, 1, 2, 17))
