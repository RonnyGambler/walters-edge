import datetime as dt

import pytest

from app.engine.nba_data_contract import (
    MODEL_INPUT_VERSION, NBATeamGame, estimated_possessions,
    paired_games, team_rates_asof, validate_team_game,
)


UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 20, 0, tzinfo=UTC)


def _pair(day=1, *, observed_day=None, game_id=None, status="final"):
    date = dt.datetime(2026, 12, day, 0, tzinfo=UTC)
    observed = dt.datetime(2026, 12, observed_day or day, 2, tzinfo=UTC)
    gid = game_id or f"g{day}"
    home = NBATeamGame("provider-a", gid, "A", "B", date, observed, status,
                       110, 85, 20, 10, 12)
    away = NBATeamGame("provider-a", gid, "B", "A", date, observed, status,
                       100, 82, 18, 9, 13)
    return home, away


def test_possessions_use_documented_box_score_formula():
    home, _ = _pair()
    assert estimated_possessions(home) == pytest.approx(95.8)


def test_pair_requires_completed_reciprocal_team_rows():
    home, away = _pair()
    assert paired_games([home, away], as_of=CUTOFF) == [(home, away)]
    assert paired_games([home], as_of=CUTOFF) == []
    bad = NBATeamGame("provider-a", "bad", "A", "C", home.game_date,
                      home.observed_at, "final", 110, 85, 20, 10, 12)
    other = NBATeamGame("provider-a", "bad", "B", "A", home.game_date,
                        home.observed_at, "final", 100, 82, 18, 9, 13)
    assert paired_games([bad, other], as_of=CUTOFF) == []


def test_pair_rejects_post_cutoff_game_or_observation():
    old_game, old_away = _pair(day=1)
    late_observed, late_away = _pair(day=2, observed_day=20, game_id="late")
    future, future_away = _pair(day=21, observed_day=21, game_id="future")
    result = paired_games(
        [old_game, old_away, late_observed, late_away, future, future_away],
        as_of=CUTOFF,
    )
    assert result == [(old_game, old_away)]


def test_duplicate_team_row_does_not_create_a_pair():
    home, away = _pair()
    assert paired_games([home, home, away], as_of=CUTOFF) == []


def test_team_rates_need_minimum_games_and_are_asof_safe():
    rows = []
    for day in range(1, 7):
        rows.extend(_pair(day=day))
    rates = team_rates_asof(rows, "A", as_of=CUTOFF, min_games=5)
    assert rates is not None
    assert rates.games == 6
    assert rates.contract_version == MODEL_INPUT_VERSION
    assert rates.offensive_rating > 0
    assert rates.defensive_rating > 0
    assert rates.pace > 0
    assert team_rates_asof(rows[:8], "A", as_of=CUTOFF, min_games=5) is None


def test_invalid_or_unfinalized_rows_fail_closed():
    home, _ = _pair(status="live")
    with pytest.raises(ValueError):
        validate_team_game(home)
    invalid = NBATeamGame("provider-a", "x", "A", "B", home.game_date,
                          home.observed_at, "final", 110, 85, 20, -1, 12)
    with pytest.raises(ValueError):
        validate_team_game(invalid)
    naive = NBATeamGame("provider-a", "x", "A", "B",
                        dt.datetime(2026, 12, 1), home.observed_at,
                        "final", 110, 85, 20, 10, 12)
    with pytest.raises(ValueError):
        validate_team_game(naive)


def test_pair_rejects_mixed_observation_versions_for_two_teams():
    home, away = _pair()
    later_away = NBATeamGame(
        away.provider, away.provider_game_id, away.provider_team_id,
        away.opponent_provider_team_id, away.game_date,
        away.observed_at + dt.timedelta(minutes=1), away.status,
        away.points, away.field_goals_attempted, away.free_throws_attempted,
        away.offensive_rebounds, away.turnovers,
    )
    assert paired_games([home, later_away], as_of=CUTOFF) == []
