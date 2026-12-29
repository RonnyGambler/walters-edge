import datetime as dt

import pytest

from app.engine.nba_ingestion import (
    NORMALIZER_VERSION, normalize_provider_game, plan_team_history_windows,
)


UTC = dt.timezone.utc


def _payload(status="final"):
    return {
        "game_id": 987654,
        "game_date": "2026-12-10T00:00:00Z",
        "status": status,
        "teams": [
            {"team_id": "home-1", "opponent_team_id": "away-2",
             "points": 112, "field_goals_attempted": 88,
             "free_throws_attempted": 21, "offensive_rebounds": 10, "turnovers": 12},
            {"team_id": "away-2", "opponent_team_id": "home-1",
             "points": 106, "field_goals_attempted": 84,
             "free_throws_attempted": 18, "offensive_rebounds": 8, "turnovers": 14},
        ],
    }


def test_normalizes_canonical_provider_game_and_preserves_ids():
    home, away = normalize_provider_game(
        _payload(), provider="licensed-feed",
        observed_at="2026-12-10T03:00:00+00:00",
    )
    assert home.provider_game_id == "987654"
    assert home.provider_team_id == "home-1"
    assert home.opponent_provider_team_id == away.provider_team_id
    assert home.game_date.tzinfo == UTC
    assert home.observed_at.tzinfo == UTC
    assert NORMALIZER_VERSION == "nba-canonical-v1"


def test_normalizer_rejects_live_or_malformed_provider_records():
    with pytest.raises(ValueError):
        normalize_provider_game(_payload("live"), provider="feed",
                                observed_at="2026-12-10T03:00:00Z")
    bad = _payload()
    bad["teams"][1]["team_id"] = "wrong-id"
    with pytest.raises(ValueError):
        normalize_provider_game(bad, provider="feed",
                                observed_at="2026-12-10T03:00:00Z")
    with pytest.raises(ValueError):
        normalize_provider_game(_payload(), provider="feed",
                                observed_at="2026-12-10T03:00:00")


def test_history_planner_is_bounded_newest_first_and_team_scoped():
    windows = plan_team_history_windows(
        ["team-2", "team-1"], dt.date(2026, 10, 1), dt.date(2026, 12, 29),
        window_days=14, max_windows=2,
    )
    assert len(windows) == 2
    assert windows[0].team_ids == ("team-1", "team-2")
    assert windows[0].end_date == dt.date(2026, 12, 29)
    assert windows[1].end_date == windows[0].start_date - dt.timedelta(days=1)
    assert (windows[0].end_date - windows[0].start_date).days == 13


def test_history_planner_rejects_unbounded_or_invalid_requests():
    with pytest.raises(ValueError):
        plan_team_history_windows([], dt.date(2026, 1, 1), dt.date(2026, 1, 2))
    with pytest.raises(ValueError):
        plan_team_history_windows(["A"], dt.date(2026, 1, 2), dt.date(2026, 1, 1))
    with pytest.raises(ValueError):
        plan_team_history_windows(["A"], dt.date(2026, 1, 1), dt.date(2026, 2, 1),
                                  window_days=90)
