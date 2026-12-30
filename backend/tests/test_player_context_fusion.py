"""Offline tests for non-additive player fixture evidence aggregation."""
import copy

import pytest

from app.engine.player_context_fusion import aggregate_player_fixture_evidence


def projection(*, status="available", observations=None):
    return {
        "contract": "canonical_player_fixture_context.v1",
        "sport": "SOC",
        "match_id": 77,
        "kickoff_at": "2027-01-02T20:00:00+00:00",
        "feature_cutoff": "2027-01-02T17:00:00+00:00",
        "status": status,
        "observations": observations or [],
        "missing_means_healthy": False,
    }


def observation(player=501, kind="lineup", provider="api_football", **overrides):
    row = {
        "canonical_player_id": player,
        "canonical_team_id": 10,
        "team_side": "home",
        "observation_type": kind,
        "provider": provider,
        "observed_at": "2027-01-02T16:00:00+00:00",
        "facts": {},
    }
    row.update(overrides)
    return row


def test_groups_multiple_domains_under_one_canonical_player():
    result = aggregate_player_fixture_evidence(projection(observations=[
        observation(kind="injury", facts={"status_normalized": "questionable"}),
        observation(kind="lineup", facts={"is_starter": True}),
        observation(kind="player_stats", facts={"minutes_played": 75}),
    ]))
    assert result["status"] == "available"
    assert len(result["players"]) == 1
    player = result["players"][0]
    assert len(player["evidence"]["injury"]) == 1
    assert len(player["evidence"]["lineup"]) == 1
    assert len(player["evidence"]["player_stats"]) == 1


def test_does_not_sum_minutes_or_collapse_provider_evidence():
    first = observation(kind="player_stats", facts={"minutes_played": 75})
    second = observation(
        kind="player_stats",
        provider="other_provider",
        facts={"minutes_played": 74},
        observed_at="2027-01-02T16:05:00+00:00",
    )
    result = aggregate_player_fixture_evidence(projection(
        status="provisional",
        observations=[first, second],
    ))
    player = result["players"][0]
    assert len(player["evidence"]["player_stats"]) == 2
    assert [row["facts"]["minutes_played"] for row in player["evidence"]["player_stats"]] == [75, 74]
    assert result["policy"]["minutes_are_never_summed"] is True


def test_duplicate_cross_provider_review_is_preserved_separately():
    duplicate = {
        "canonical_player_id": 501,
        "observation_type": "lineup",
        "status": "duplicate_cross_provider",
        "evidence": [
            observation(provider="api_football"),
            observation(provider="other_provider"),
        ],
    }
    result = aggregate_player_fixture_evidence(projection(
        status="provisional",
        observations=[duplicate],
    ))
    assert result["status"] == "provisional"
    assert len(result["duplicate_reviews"]) == 1
    assert result["players"] == []


def test_conflict_is_preserved_and_raises_projection_status():
    conflict = {
        "canonical_player_id": 501,
        "observation_type": "injury",
        "status": "conflict",
        "reason": "cross_provider_fact_conflict",
        "evidence": [],
    }
    result = aggregate_player_fixture_evidence(projection(
        status="conflict",
        observations=[conflict],
    ))
    assert result["status"] == "conflict"
    assert result["conflicts"] == [conflict]


def test_same_player_assigned_to_two_fixture_teams_becomes_conflict():
    result = aggregate_player_fixture_evidence(projection(observations=[
        observation(),
        observation(canonical_team_id=20, team_side="away", kind="player_stats"),
    ]))
    assert result["status"] == "conflict"
    assert result["conflicts"][0]["reason"] == "player_has_multiple_fixture_team_assignments"


def test_empty_context_stays_unknown_and_never_means_healthy():
    result = aggregate_player_fixture_evidence(projection(status="unknown"))
    assert result["status"] == "unknown"
    assert result["players"] == []
    assert result["policy"]["missing_means_healthy"] is False


def test_invalid_contract_and_malformed_ids_fail_closed():
    with pytest.raises(ValueError, match="unsupported"):
        aggregate_player_fixture_evidence({"contract": "other"})
    with pytest.raises(ValueError, match="positive integer"):
        aggregate_player_fixture_evidence(projection(observations=[
            observation(player=True),
        ]))


def test_input_projection_is_not_mutated():
    source = projection(observations=[observation()])
    before = copy.deepcopy(source)
    aggregate_player_fixture_evidence(source)
    assert source == before
