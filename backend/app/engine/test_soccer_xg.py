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


@pytest.mark.parametrize("kwargs", [
    {"min_matches": True}, {"min_matches": 1.5},
    {"half_life_days": True}, {"half_life_days": float("inf")},
    {"prior_strength": True}, {"prior_strength": float("nan")},
])
def test_xg_engine_rejects_invalid_configuration(kwargs):
    with pytest.raises(ValueError, match="configuration"):
        SoccerXGEngine(**kwargs)


@pytest.mark.parametrize("league_xg", [True, "1.4", float("inf"), float("nan")])
def test_xg_engine_rejects_non_numeric_or_non_finite_league_average(league_xg):
    with pytest.raises(ValueError, match="league_xg"):
        SoccerXGEngine().fit([], as_of=AS_OF, league_xg=league_xg)


def test_xg_engine_rejects_invalid_observation_identity_and_type():
    engine = SoccerXGEngine()
    bad_id = XGObservation(True, 1, AS_OF - dt.timedelta(days=1), 1.0, 1.0)
    with pytest.raises(ValueError, match="positive integers"):
        engine.fit([bad_id], as_of=AS_OF, league_xg=1.4)
    with pytest.raises(ValueError, match="XGObservation"):
        engine.fit([object()], as_of=AS_OF, league_xg=1.4)


def test_xg_engine_rejects_invalid_team_ids_and_home_multiplier():
    fitted = SoccerXGEngine().fit(
        rows(1, 1.5, 1.2) + rows(2, 1.1, 1.3, start=20),
        as_of=AS_OF, league_xg=1.4,
    )
    with pytest.raises(ValueError, match="team IDs"):
        SoccerXGEngine.expected_goals(fitted, True, 2)
    with pytest.raises(ValueError, match="home_multiplier"):
        SoccerXGEngine.expected_goals(fitted, 1, 2, home_multiplier=True)


def test_walk_forward_predictions_are_invariant_to_later_observations():
    engine = SoccerXGEngine(min_matches=5)
    prior = rows(1, 1.7, 0.9, count=6)
    cutoff = AS_OF
    later = [
        XGObservation(1, 900 + i, cutoff + dt.timedelta(days=i + 1), 8.0, 0.1)
        for i in range(4)
    ]
    before = engine.fit(prior, as_of=cutoff, league_xg=1.4)
    with_future_rows = engine.fit(prior + later, as_of=cutoff, league_xg=1.4)
    assert with_future_rows == before


def test_xg_observations_do_not_coerce_booleans_or_numeric_strings():
    engine = SoccerXGEngine(min_matches=5)
    valid = rows(1, 1.5, 1.2, count=5)
    malformed = [
        XGObservation(1, 901, AS_OF - dt.timedelta(days=1), True, 1.0),
        XGObservation(1, 902, AS_OF - dt.timedelta(days=2), "1.5", 1.0),
    ]
    fitted = engine.fit(valid + malformed, as_of=AS_OF, league_xg=1.4)
    assert fitted.teams[1].matches == 5
