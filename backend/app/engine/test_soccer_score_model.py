import pytest

from app.engine.soccer_score_model import MODEL_VERSION, predict_scoreline


def test_scoreline_probabilities_are_normalized_and_bounded():
    result = predict_scoreline(1.55, 0.95)
    assert result.model_version == MODEL_VERSION
    assert result.home_win + result.draw + result.away_win == pytest.approx(1.0)
    assert result.over_2_5 + result.under_2_5 == pytest.approx(1.0)
    for value in (result.home_win, result.draw, result.away_win,
                  result.over_2_5, result.under_2_5, result.both_teams_score):
        assert 0.0 <= value <= 1.0


def test_equal_expected_goals_produce_symmetric_win_probabilities():
    result = predict_scoreline(1.2, 1.2)
    assert result.home_win == pytest.approx(result.away_win)
    assert result.home_win < 0.5
    assert result.draw > 0.0


def test_higher_home_xg_increases_home_win_probability():
    balanced = predict_scoreline(1.1, 1.1)
    home_favorite = predict_scoreline(1.8, 0.9)
    assert home_favorite.home_win > balanced.home_win
    assert home_favorite.away_win < balanced.away_win


@pytest.mark.parametrize("home,away", [(0, 1), (-1, 1), (float("nan"), 1), (1, float("inf"))])
def test_invalid_expected_goals_are_rejected(home, away):
    with pytest.raises(ValueError):
        predict_scoreline(home, away)


def test_score_grid_size_is_bounded():
    with pytest.raises(ValueError):
        predict_scoreline(1.2, 1.1, max_goals=100)
