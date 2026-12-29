import datetime as dt

import pytest

from app.engine.soccer_xg import SoccerXGEngine, XGObservation


UTC = dt.timezone.utc
AS_OF = dt.datetime(2026, 12, 1, tzinfo=UTC)


def rows(team_id, xgf, xga, *, start=1, count=6, days_ago=()):
    result = []
    for i in range(count):
        age = days_ago[i] if days_ago else 30 + i * 10
        result.append(XGObservation(
            team_id=team_id,
            fixture_id=start + i,
            played_at=AS_OF - dt.timedelta(days=age),
            xg_for=xgf,
            xg_against=xga,
        ))
    return result


def test_xg_engine_fits_shrunk_team_strengths_and_expected_goals():
    engine = SoccerXGEngine(min_matches=5, prior_strength=5)
    observations = rows(1, 2.0, 0.8) + rows(2, 0.8, 2.0, start=20)
    fitted = engine.fit(observations, as_of=AS_OF, league_xg=1.4)

    assert fitted.teams[1].attack > 1.0
    assert fitted.teams[1].concession < 1.0
    assert fitted.teams[2].attack < 1.0
    home_xg, away_xg = engine.expected_goals(fitted, 1, 2)
    assert home_xg > away_xg
    assert home_xg > 0 and away_xg > 0


def test_xg_engine_excludes_observations_at_or_after_cutoff():
    engine = SoccerXGEngine(min_matches=5)
    historical = rows(1, 1.8, 1.0, count=4)
    future = XGObservation(1, 99, AS_OF + dt.timedelta(seconds=1), 4.0, 0.1)
    at_cutoff = XGObservation(1, 100, AS_OF, 4.0, 0.1)

    fitted = engine.fit(historical + [future, at_cutoff], as_of=AS_OF, league_xg=1.4)
    assert 1 not in fitted.teams


def test_xg_engine_rejects_duplicate_team_fixture_observations():
    engine = SoccerXGEngine()
    duplicate = XGObservation(1, 7, AS_OF - dt.timedelta(days=1), 1.2, 1.1)
    with pytest.raises(ValueError, match="duplicate"):
        engine.fit([duplicate, duplicate], as_of=AS_OF, league_xg=1.4)


def test_xg_engine_requires_both_teams_to_have_minimum_history():
    engine = SoccerXGEngine(min_matches=5)
    fitted = engine.fit(rows(1, 1.5, 1.2) + rows(2, 1.1, 1.3, count=4),
                        as_of=AS_OF, league_xg=1.4)
    assert 1 in fitted.teams
    assert 2 not in fitted.teams
    with pytest.raises(ValueError, match="both teams"):
        engine.expected_goals(fitted, 1, 2)


def test_xg_engine_rejects_invalid_league_average():
    engine = SoccerXGEngine()
    with pytest.raises(ValueError):
        engine.fit([], as_of=AS_OF, league_xg=0)


def test_xg_engine_ignores_missing_and_non_finite_observations():
    engine = SoccerXGEngine(min_matches=5)
    valid = rows(1, 1.5, 1.2, count=5)
    missing = XGObservation(1, 101, AS_OF - dt.timedelta(days=1), None, 1.0)
    non_finite = XGObservation(1, 102, AS_OF - dt.timedelta(days=1), float("nan"), 1.0)
    fitted = engine.fit(valid + [missing, non_finite], as_of=AS_OF, league_xg=1.4)
    assert fitted.teams[1].matches == 5
