"""End-to-end offline player context contract pipeline tests."""
import datetime as dt

from app.engine.canonical_player_fixture_context import project_canonical_player_observations
from app.engine.player_context_fusion import (
    aggregate_player_fixture_evidence,
    attach_player_minutes_history,
)
from app.engine.player_minutes_history import project_player_minutes_history
from app.engine.player_observation_adapter import (
    build_injury_observations_from_envelope,
    build_player_observations_from_normalized_fixture,
)
from app.ingest.player_data import normalize_fixture_players

UTC = dt.timezone.utc
KICKOFF = dt.datetime(2027, 1, 2, 20, tzinfo=UTC)
CUTOFF = dt.datetime(2027, 1, 2, 17, tzinfo=UTC)
OBSERVED = dt.datetime(2027, 1, 2, 16, tzinfo=UTC)


def _player(pid, minutes):
    return {
        "player": {"id": pid, "name": f"Player {pid}"},
        "statistics": [{"games": {"minutes": minutes}}],
    }


def test_normalized_player_and_injury_evidence_flows_to_one_canonical_player():
    normalized = normalize_fixture_players(
        9001,
        [
            {"team": {"id": 10}, "players": [_player(501, 90)]},
            {"team": {"id": 20}, "players": [_player(502, 75)]},
        ],
        expected_team_ids=(10, 20),
    )
    stats = build_player_observations_from_normalized_fixture(
        normalized,
        data_type="players",
        provider="api_football",
        sport="SOC",
        provider_fixture_id="9001",
        observed_at=OBSERVED,
    )
    injury = build_injury_observations_from_envelope({
        "fetch_id": "injury-fetch-1",
        "provider": "api_football",
        "sport": "SOC",
        "observed_at": OBSERVED,
        "coverage_status": "complete",
        "observations": [{
            "provider_player_id": "501",
            "provider_team_id": "10",
            "provider_fixture_id": "9001",
            "status_normalized": "out",
        }],
    })
    player_rows = [
        {
            "provider": "api_football",
            "sport": "SOC",
            "provider_player_id": str(pid),
            "canonical_player_id": pid + 1000,
            "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
            "valid_to": None,
            "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
        }
        for pid in (501, 502)
    ]
    team_rows = [
        {
            "provider": "api_football",
            "sport": "SOC",
            "provider_team_id": str(team_id),
            "canonical_team_id": team_id,
            "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
            "valid_to": None,
            "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
        }
        for team_id in (10, 20)
    ]
    affiliation_rows = [
        {
            "canonical_player_id": pid + 1000,
            "sport": "SOC",
            "canonical_team_id": team_id,
            "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
            "valid_to": None,
            "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
        }
        for pid, team_id in ((501, 10), (502, 20))
    ]
    projection = project_canonical_player_observations(
        {
            "sport": "SOC",
            "match_id": 77,
            "home_team_id": 10,
            "away_team_id": 20,
            "kickoff_at": KICKOFF,
            "provider_fixture_ids": {"api_football": "9001"},
        },
        stats + injury,
        player_crosswalk_rows=player_rows,
        team_crosswalk_rows=team_rows,
        affiliation_rows=affiliation_rows,
        feature_cutoff=CUTOFF,
    )
    fused = aggregate_player_fixture_evidence(projection)
    minutes_history = project_player_minutes_history(
        {
            "match_id": 77,
            "kickoff_at": KICKOFF,
            "home_team_id": 10,
            "away_team_id": 20,
        },
        [{
            "canonical_player_id": 1501,
            "canonical_fixture_id": 78,
            "played_at": KICKOFF - dt.timedelta(days=7),
            "observed_at": CUTOFF - dt.timedelta(days=1),
            "match_status": "final",
            "minutes_played": 85,
            "identity_status": "verified",
            "provider": "api_football",
            "source_record_id": "historical-player-501",
        }],
        feature_cutoff=CUTOFF,
    )
    fused = attach_player_minutes_history(fused, minutes_history)

    assert projection["status"] == "available"
    assert fused["status"] == "available"
    assert fused["minutes_history_attached_count"] == 1
    assert len(fused["players"]) == 2
    home = next(row for row in fused["players"] if row["canonical_player_id"] == 1501)
    away = next(row for row in fused["players"] if row["canonical_player_id"] == 1502)
    assert home["team_side"] == "home"
    assert home["evidence"]["injury"][0]["facts"]["status_normalized"] == "out"
    assert home["evidence"]["player_stats"][0]["facts"]["minutes_played"] == 90
    assert home["historical_minutes"]["minutes_total"] == 85
    assert away["team_side"] == "away"
    assert away["evidence"]["player_stats"][0]["facts"]["minutes_played"] == 75
