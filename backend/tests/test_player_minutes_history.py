"""Offline tests for strict as-of player minutes history projection."""
import datetime as dt

import pytest

from app.engine.player_minutes_history import project_player_minutes_history

UTC = dt.timezone.utc
KICKOFF = dt.datetime(2027, 1, 2, 20, tzinfo=UTC)
CUTOFF = dt.datetime(2027, 1, 2, 17, tzinfo=UTC)


def target():
    return {
        "match_id": 99,
        "kickoff_at": KICKOFF,
        "home_team_id": 10,
        "away_team_id": 20,
    }


def row(fixture_id=1, *, player=501, minutes=90, played_days_ago=7, observed_at=None, **overrides):
    value = {
        "canonical_player_id": player,
        "canonical_fixture_id": fixture_id,
        "played_at": KICKOFF - dt.timedelta(days=played_days_ago),
        "observed_at": observed_at or CUTOFF - dt.timedelta(hours=1),
        "match_status": "final",
        "minutes_played": minutes,
        "identity_status": "verified",
        "provider": "api_football",
        "source_record_id": f"record-{fixture_id}-{player}",
    }
    value.update(overrides)
    return value


def project(rows, *, max_appearances=5, cutoff=CUTOFF):
    return project_player_minutes_history(
        target(),
        rows,
        feature_cutoff=cutoff,
        max_appearances=max_appearances,
    )


def test_projects_recent_finalized_prior_minutes_in_reverse_chronological_order():
    result = project([
        row(1, minutes=90, played_days_ago=10),
        row(2, minutes=75, played_days_ago=5),
        row(3, minutes=60, played_days_ago=2),
    ], max_appearances=3)
    player = result["players"][0]
    assert player["appearances_count"] == 3
    assert [item["canonical_fixture_id"] for item in player["appearances"]] == [3, 2, 1]
    assert player["minutes_total"] == 225
    assert player["minutes_mean"] == 75
    assert player["status"] == "available"


def test_target_future_and_post_cutoff_fixtures_are_excluded():
    result = project([
        row(99, minutes=90),
        row(4, played_days_ago=-1),
        row(5, observed_at=CUTOFF),
    ], max_appearances=1)
    assert result["status"] == "unknown"
    assert result["players"] == []
    assert set(result["rejection_reasons"]) == {
        "target_fixture_excluded",
        "fixture_not_before_target_kickoff",
        "observed_at_or_after_cutoff",
    }


def test_non_final_and_unverified_identity_rows_are_excluded():
    result = project([
        row(1, match_status="live"),
        row(2, identity_status="unresolved"),
    ])
    assert result["players"] == []
    assert set(result["rejection_reasons"]) == {
        "historical_match_not_final",
        "identity_unverified",
    }


def test_cross_provider_duplicates_are_preserved_and_never_summed():
    first = row(1, minutes=90, provider="api_football")
    second = row(1, minutes=90, provider="other_provider", source_record_id="other-1")
    result = project([first, second], max_appearances=1)
    player = result["players"][0]
    assert player["status"] == "provisional"
    assert player["minutes_total"] is None
    assert player["appearances"][0]["status"] == "duplicate_cross_provider"
    assert len(player["appearances"][0]["evidence"]) == 2


def test_missing_minutes_from_one_provider_is_incomplete_not_conflicting():
    result = project([
        row(1, minutes=None, provider="api_football"),
        row(1, minutes=90, provider="other_provider", source_record_id="other-1"),
    ], max_appearances=1)
    player = result["players"][0]
    assert player["status"] == "provisional"
    assert player["minutes_total"] is None
    assert player["appearances"][0]["status"] == "duplicate_cross_provider"


def test_cross_provider_disagreement_in_minutes_is_conflict():
    result = project([
        row(1, minutes=90, provider="api_football"),
        row(1, minutes=75, provider="other_provider", source_record_id="other-1"),
    ], max_appearances=1)
    assert result["status"] == "conflict"
    assert result["players"][0]["status"] == "conflict"


def test_same_provider_repeat_keeps_latest_capture_without_double_counting():
    earlier = row(1, minutes=90, observed_at=CUTOFF - dt.timedelta(hours=2))
    later = row(1, minutes=90, observed_at=CUTOFF - dt.timedelta(hours=1))
    result = project([earlier, later], max_appearances=1)
    player = result["players"][0]
    assert player["status"] == "available"
    assert player["minutes_total"] == 90
    assert player["appearances"][0]["observed_at"] == later["observed_at"].isoformat()


def test_missing_minutes_are_partial_not_zero():
    result = project([row(1, minutes=None)], max_appearances=1)
    player = result["players"][0]
    assert player["minutes_total"] is None
    assert player["minutes_mean"] is None
    assert player["minutes_known_count"] == 0
    assert player["minutes_coverage"] == "partial"
    assert player["status"] == "provisional"


def test_finalized_stats_cannot_be_observed_before_historical_fixture():
    played_at = KICKOFF - dt.timedelta(days=2)
    with pytest.raises(ValueError, match="cannot be observed before"):
        project([row(1, played_at=played_at, observed_at=played_at - dt.timedelta(minutes=1))])


def test_invalid_minutes_cutoff_and_window_fail_closed():
    with pytest.raises(ValueError, match="non-negative integer"):
        project([row(1, minutes=True)])
    with pytest.raises(ValueError, match="strictly before"):
        project([], cutoff=KICKOFF)
    with pytest.raises(ValueError, match="max_appearances"):
        project([], max_appearances=0)
    with pytest.raises(ValueError, match="timezone-aware"):
        project([row(1, played_at=dt.datetime(2026, 12, 1))])
