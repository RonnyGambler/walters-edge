import pytest

from app.engine.nba_model import MODEL_VERSION, project_game


BASE = dict(
    home_off_rating=115.0, home_def_rating=110.0,
    away_off_rating=110.0, away_def_rating=115.0,
    home_pace=99.0, away_pace=101.0, league_off_rating=112.0,
)


def test_projection_uses_average_pace_and_efficiency():
    result = project_game(**BASE)
    assert result.model_version == MODEL_VERSION
    assert result.possessions == pytest.approx(100.0)
    assert result.home_points > 0 and result.away_points > 0
    assert result.expected_margin == pytest.approx(result.home_points - result.away_points)


def test_home_court_and_point_adjustments_are_explicit():
    neutral = project_game(**BASE)
    adjusted = project_game(**BASE, home_court_points=2.0, home_adjustment=1.0, away_adjustment=-1.0)
    assert adjusted.expected_margin - neutral.expected_margin == pytest.approx(4.0)


def test_equal_inputs_are_symmetric_without_home_advantage():
    equal = dict(home_off_rating=112.0, home_def_rating=112.0,
                 away_off_rating=112.0, away_def_rating=112.0,
                 home_pace=100.0, away_pace=100.0, league_off_rating=112.0)
    result = project_game(**equal)
    assert result.home_points == pytest.approx(result.away_points)
    assert result.expected_margin == pytest.approx(0.0)


def test_invalid_inputs_fail_closed():
    with pytest.raises(ValueError):
        project_game(**{**BASE, "home_pace": 0})
    with pytest.raises(ValueError):
        project_game(**{**BASE, "home_off_rating": float("nan")})


@pytest.mark.parametrize("bad_value", [True, False, "115.0", "nan", float("inf")])
def test_malformed_numeric_inputs_are_rejected(bad_value):
    with pytest.raises(ValueError):
        project_game(**{**BASE, "home_off_rating": bad_value})


@pytest.mark.parametrize("bad_adjustment", [True, "1.0", float("nan")])
def test_adjustments_must_be_real_finite_numbers(bad_adjustment):
    with pytest.raises(ValueError):
        project_game(**BASE, home_adjustment=bad_adjustment)
