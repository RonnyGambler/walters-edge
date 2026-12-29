"""Independent NBA efficiency/pace margin model.

Pure offline component. It requires sourced pregame ratings and does not infer
possessions, player impact, or calibration parameters from final scores alone.
No live pipeline or stake integration is performed here.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite


MODEL_VERSION = "nba-efficiency-pace-v1"


@dataclass(frozen=True)
class NBAGameProjection:
    possessions: float
    home_points: float
    away_points: float
    expected_margin: float
    model_version: str = MODEL_VERSION


def project_game(*, home_off_rating: float, home_def_rating: float,
                 away_off_rating: float, away_def_rating: float,
                 home_pace: float, away_pace: float,
                 league_off_rating: float, home_court_points: float = 0.0,
                 home_adjustment: float = 0.0, away_adjustment: float = 0.0) -> NBAGameProjection:
    """Project points from pregame ratings expressed per 100 possessions.

    Off/def ratings and pace must be computed strictly from games before tipoff.
    Adjustments are point deltas (e.g. validated rest/player adjustments); defaults
    are neutral, never guessed.
    """
    values = (home_off_rating, home_def_rating, away_off_rating, away_def_rating,
              home_pace, away_pace, league_off_rating, home_court_points,
              home_adjustment, away_adjustment)
    # Reject bools and numeric strings: silently coercing either can hide
    # malformed provider data (bool is a subclass of int in Python).
    if any(
        not isinstance(value, (int, float)) or isinstance(value, bool)
        or not isfinite(float(value))
        for value in values
    ):
        raise ValueError("NBA inputs must be finite numeric values (not bools or strings)")
    if min(home_off_rating, home_def_rating, away_off_rating, away_def_rating,
           home_pace, away_pace, league_off_rating) <= 0:
        raise ValueError("ratings, pace and league average must be > 0")

    possessions = (home_pace + away_pace) / 2.0
    home_eff = home_off_rating * away_def_rating / league_off_rating
    away_eff = away_off_rating * home_def_rating / league_off_rating
    home_points = possessions * home_eff / 100.0 + home_court_points + home_adjustment
    away_points = possessions * away_eff / 100.0 + away_adjustment
    return NBAGameProjection(
        possessions=possessions,
        home_points=home_points,
        away_points=away_points,
        expected_margin=home_points - away_points,
    )
