"""Offline tests for normalized player data observation adapter."""
import datetime as dt

import pytest

from app.engine.player_observation_adapter import build_player_observations_from_normalized_fixture
from app.ingest.player_data import normalize_fixture_lineups, normalize_fixture_players

UTC = dt.timezone.utc
OBSERVED = dt.datetime(2027, 1, 2, 16, tzinfo=UTC)


def player(pid, minutes=90):
    return {
        "player": {"id": pid, "name": f"Player {pid}"},
        "statistics": [{"games": {"minutes": minutes, "substitute": False}}],
    }


def lineup(team_id, ids):
    return {
        "team": {"id": team_id},
        "startXI": [{"player": {"id": pid, "number": index, "pos": "M"}} for index, pid in enumerate(ids, 1)],
        "substitutes": [],
        "coach": None,
    }


def test_adapts_complete_normalized_player_stats_with_capture_provenance():
    normalized = normalize_fixture_players(
        9001,
        [
            {"team": {"id": 10}, "players": [player(101, 90)]},
            {"team": {"id": 20}, "players": [player(201, 75)]},
        ],
        expected_team_ids=(10, 20),
    )
    result = build_player_observations_from_normalized_fixture(
        normalized,
        data_type="players",
        provider="api_football",
        sport="soc",
        provider_fixture_id="9001",
        observed_at=OBSERVED,
    )
    assert len(result) == 2
    assert result[0]["observation_type"] == "player_stats"
    assert result[0]["provider_player_id"] == 101
    assert result[0]["provider_team_id"] == 10
    assert result[0]["minutes_played"] == 90
    assert result[0]["coverage_status"] == "complete"


def test_adapts_confirmed_lineup_without_guessing_player_minutes():
    normalized = normalize_fixture_lineups(
        9001,
        [lineup(10, range(101, 112)), lineup(20, range(201, 212))],
        expected_team_ids=(10, 20),
    )
    result = build_player_observations_from_normalized_fixture(
        normalized,
        data_type="lineups",
        provider="api_football",
        sport="SOC",
        provider_fixture_id=9001,
        observed_at=OBSERVED,
    )
    assert len(result) == 22
    assert all(row["coverage_status"] == "complete" for row in result)
    assert all(row["minutes_played"] is None for row in result)
    assert all(row["is_starter"] is True for row in result)


def test_partial_normalizer_coverage_stays_partial():
    normalized = normalize_fixture_players(
        9001,
        [{"team": {"id": 10}, "players": [player(101)]}],
        expected_team_ids=(10, 20),
    )
    result = build_player_observations_from_normalized_fixture(
        normalized,
        data_type="players",
        provider="api_football",
        sport="SOC",
        provider_fixture_id="9001",
        observed_at=OBSERVED,
    )
    assert result[0]["coverage_status"] == "partial"


def test_rejects_unverified_coverage_or_mismatched_fixture_identity():
    normalized = normalize_fixture_players(
        9001,
        [{"team": {"id": 10}, "players": [player(101)]}],
        expected_team_ids=None,
    )
    with pytest.raises(ValueError, match="coverage"):
        build_player_observations_from_normalized_fixture(
            normalized,
            data_type="players",
            provider="api_football",
            sport="SOC",
            provider_fixture_id="9001",
            observed_at=OBSERVED,
        )
    complete = normalize_fixture_players(
        9001,
        [
            {"team": {"id": 10}, "players": [player(101)]},
            {"team": {"id": 20}, "players": [player(201)]},
        ],
        expected_team_ids=(10, 20),
    )
    with pytest.raises(ValueError, match="does not match"):
        build_player_observations_from_normalized_fixture(
            complete,
            data_type="players",
            provider="api_football",
            sport="SOC",
            provider_fixture_id="9002",
            observed_at=OBSERVED,
        )


def test_rejects_naive_capture_time_and_unknown_data_type():
    normalized = normalize_fixture_players(
        9001,
        [
            {"team": {"id": 10}, "players": [player(101)]},
            {"team": {"id": 20}, "players": [player(201)]},
        ],
        expected_team_ids=(10, 20),
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        build_player_observations_from_normalized_fixture(
            normalized,
            data_type="players",
            provider="api_football",
            sport="SOC",
            provider_fixture_id="9001",
            observed_at=dt.datetime(2027, 1, 2, 16),
        )
    with pytest.raises(ValueError, match="data_type"):
        build_player_observations_from_normalized_fixture(
            normalized,
            data_type="other",
            provider="api_football",
            sport="SOC",
            provider_fixture_id="9001",
            observed_at=OBSERVED,
        )
