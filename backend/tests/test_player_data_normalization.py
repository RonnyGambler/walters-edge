"""Offline contract tests for API-Football player stats and lineups."""
import pytest

from app.ingest.player_data import normalize_fixture_lineups, normalize_fixture_players


def _player(player_id, minutes=90, rating="7.2", substitute=False):
    return {
        "player": {"id": player_id, "name": f"Player {player_id}"},
        "statistics": [{
            "games": {
                "minutes": minutes,
                "position": "Midfielder",
                "rating": rating,
                "substitute": substitute,
            },
            "goals": {"total": None, "assists": 1},
        }],
    }


def _lineup(team_id, start_ids, substitute_ids=()):
    return {
        "team": {"id": team_id, "name": f"Team {team_id}"},
        "formation": "4-3-3",
        "coach": {"id": team_id + 1000, "name": f"Coach {team_id}"},
        "startXI": [{"player": {"id": pid, "name": f"Player {pid}", "number": n, "pos": "M", "grid": "2:1"}}
                    for n, pid in enumerate(start_ids, start=1)],
        "substitutes": [{"player": {"id": pid, "name": f"Player {pid}", "number": n, "pos": "F", "grid": None}}
                        for n, pid in enumerate(substitute_ids, start=12)],
    }


def test_normalize_fixture_players_preserves_nulls_and_provider_ids():
    result = normalize_fixture_players(
        9001,
        [
            {"team": {"id": 10}, "players": [_player(101), _player(102, minutes=None, rating=None)]},
            {"team": {"id": 20}, "players": [_player(201, minutes="65", substitute=True)]},
        ],
        expected_team_ids=(10, 20),
    )

    assert result["coverage_status"] == "both_teams_present"
    assert result["team_ids"] == [10, 20]
    assert result["missing_team_ids"] == []
    assert result["players"][0]["player_id"] == 101
    assert result["players"][0]["minutes"] == 90
    assert result["players"][1]["minutes"] is None
    assert result["players"][1]["rating"] is None
    assert result["players"][2]["minutes"] == 65
    assert result["players"][2]["substitute"] is True
    assert result["players"][0]["statistics"][0]["goals"]["total"] is None


def test_normalize_fixture_players_marks_missing_team_as_partial():
    result = normalize_fixture_players(
        9001, [{"team": {"id": 10}, "players": [_player(101)]}],
        expected_team_ids=(10, 20),
    )

    assert result["coverage_status"] == "partial"
    assert result["missing_team_ids"] == [20]


def test_normalize_fixture_players_rejects_duplicate_or_foreign_identity():
    with pytest.raises(ValueError, match="duplicate player ID"):
        normalize_fixture_players(
            9001,
            [
                {"team": {"id": 10}, "players": [_player(101)]},
                {"team": {"id": 20}, "players": [_player(101)]},
            ],
            expected_team_ids=(10, 20),
        )
    with pytest.raises(ValueError, match="unexpected team ID"):
        normalize_fixture_players(
            9001, [{"team": {"id": 30}, "players": [_player(101)]}],
            expected_team_ids=(10, 20),
        )


def test_normalize_fixture_lineups_confirms_two_complete_starting_elevens():
    result = normalize_fixture_lineups(
        9001,
        [
            _lineup(10, range(101, 112), (150,)),
            _lineup(20, range(201, 212), (250,)),
        ],
        expected_team_ids=(10, 20),
    )

    assert result["coverage_status"] == "confirmed"
    assert result["team_ids"] == [10, 20]
    assert len(result["teams"][0]["members"]) == 12
    assert result["teams"][0]["members"][0]["role"] == "starter"
    assert result["teams"][0]["members"][-1]["role"] == "substitute"


def test_normalize_fixture_lineups_does_not_confirm_a_missing_team():
    result = normalize_fixture_lineups(
        9001, [_lineup(10, range(101, 112))], expected_team_ids=(10, 20),
    )

    assert result["coverage_status"] == "partial"
    assert result["missing_team_ids"] == [20]


def test_normalize_fixture_lineups_rejects_duplicate_player_identity():
    team = _lineup(10, range(101, 112), (101,))
    with pytest.raises(ValueError, match="duplicate player ID"):
        normalize_fixture_lineups(9001, [team], expected_team_ids=(10, 20))

def test_normalize_fixture_lineups_rejects_player_id_reused_by_opponent():
    with pytest.raises(ValueError, match="duplicate player ID"):
        normalize_fixture_lineups(
            9001,
            [
                _lineup(10, range(101, 112)),
                _lineup(20, [101, *range(202, 212)]),
            ],
            expected_team_ids=(10, 20),
        )



def test_normalize_fixture_players_rejects_multiple_statistics_blocks():
    player = _player(101)
    player["statistics"].append({"games": {"minutes": 45}})
    with pytest.raises(ValueError, match="exactly one statistics block"):
        normalize_fixture_players(
            9001,
            [
                {"team": {"id": 10}, "players": [player]},
                {"team": {"id": 20}, "players": [_player(201)]},
            ],
            expected_team_ids=(10, 20),
        )


def test_normalize_fixture_players_rejects_boolean_rating():
    with pytest.raises(ValueError, match="player rating"):
        normalize_fixture_players(
            9001,
            [
                {"team": {"id": 10}, "players": [_player(101, rating=True)]},
                {"team": {"id": 20}, "players": [_player(201)]},
            ],
            expected_team_ids=(10, 20),
        )


def test_normalize_fixture_players_marks_empty_statistics_as_partial():
    player = _player(101)
    player["statistics"] = []
    result = normalize_fixture_players(
        9001,
        [
            {"team": {"id": 10}, "players": [player]},
            {"team": {"id": 20}, "players": [_player(201)]},
        ],
        expected_team_ids=(10, 20),
    )
    assert result["coverage_status"] == "partial"
    assert result["players"][0]["minutes"] is None
    assert result["players"][0]["rating"] is None

def test_normalize_fixture_players_marks_missing_games_object_as_partial():
    player = _player(101)
    player["statistics"] = [{"goals": {"total": 1}}]
    result = normalize_fixture_players(
        9001,
        [
            {"team": {"id": 10}, "players": [player]},
            {"team": {"id": 20}, "players": [_player(201)]},
        ],
        expected_team_ids=(10, 20),
    )
    assert result["coverage_status"] == "partial"
    assert result["players"][0]["minutes"] is None
    assert result["players"][0]["statistics"][0]["goals"]["total"] == 1


def test_normalize_fixture_players_rejects_non_ascii_minute_digits():
    player = _player(101, minutes="²")
    with pytest.raises(ValueError, match="non-negative integer"):
        normalize_fixture_players(
            9001,
            [
                {"team": {"id": 10}, "players": [player]},
                {"team": {"id": 20}, "players": [_player(201)]},
            ],
            expected_team_ids=(10, 20),
        )


def test_normalize_fixture_players_deep_copies_provider_statistics():
    player = _player(101)
    result = normalize_fixture_players(
        9001,
        [
            {"team": {"id": 10}, "players": [player]},
            {"team": {"id": 20}, "players": [_player(201)]},
        ],
        expected_team_ids=(10, 20),
    )
    player["statistics"][0]["goals"]["assists"] = 99
    assert result["players"][0]["statistics"][0]["goals"]["assists"] == 1
