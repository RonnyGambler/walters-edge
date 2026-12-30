"""Offline tests for non-additive player fixture evidence aggregation."""
import copy

import pytest

from app.engine.player_context_fusion import (
    aggregate_player_fixture_evidence,
    attach_player_minutes_history,
)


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



def minutes_history(*, match_id=77, rows=None, status="available"):
    return {
        "contract": "player_minutes_history.v1",
        "match_id": match_id,
        "status": status,
        "players": rows or [],
    }


def history_row(player=501, *, status="available"):
    return {
        "canonical_player_id": player,
        "appearances": [{"canonical_fixture_id": 1, "minutes_played": 90}],
        "appearances_count": 1,
        "minutes_known_count": 1,
        "minutes_total": 90,
        "minutes_mean": 90.0,
        "minutes_coverage": "complete",
        "status": status,
    }


def test_attaches_history_only_to_exact_current_canonical_roster_members():
    current = aggregate_player_fixture_evidence(projection(observations=[
        observation(player=501),
        observation(player=502, kind="injury", facts={"status_normalized": "out"}),
    ]))
    history = minutes_history(rows=[history_row(501), history_row(999)])
    result = attach_player_minutes_history(current, history)
    assert result["minutes_history_status"] == "available"
    assert result["minutes_history_attached_count"] == 1
    assert result["players"][0]["historical_minutes"]["minutes_total"] == 90
    assert result["players"][1]["historical_minutes"] is None


def test_history_conflict_and_unknown_are_preserved_not_imputed():
    current = aggregate_player_fixture_evidence(projection(observations=[observation()]))
    conflict = attach_player_minutes_history(
        current,
        minutes_history(rows=[history_row(status="conflict")], status="conflict"),
    )
    assert conflict["minutes_history_status"] == "conflict"
    unknown = attach_player_minutes_history(current, minutes_history())
    assert unknown["minutes_history_status"] == "unknown"
    assert unknown["players"][0]["historical_minutes"] is None


def test_history_conflict_for_player_outside_current_roster_does_not_poison_context():
    current = aggregate_player_fixture_evidence(projection(observations=[observation(player=501)]))
    result = attach_player_minutes_history(
        current,
        minutes_history(rows=[history_row(999, status="conflict")], status="conflict"),
    )
    assert result["minutes_history_status"] == "unknown"
    assert result["minutes_history_attached_count"] == 0


def test_minutes_history_join_requires_matching_fixture_and_unique_player_rows():
    current = aggregate_player_fixture_evidence(projection(observations=[observation()]))
    with pytest.raises(ValueError, match="match IDs"):
        attach_player_minutes_history(current, minutes_history(match_id=88))
    with pytest.raises(ValueError, match="one row per"):
        attach_player_minutes_history(
            current,
            minutes_history(rows=[history_row(501), history_row(501)]),
        )
