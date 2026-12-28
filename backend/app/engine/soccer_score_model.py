"""Independent soccer scoreline model based on expected goals.

This is an offline candidate model, not connected to live picks or stakes.
It uses independent Poisson goal counts; no Dixon-Coles correction is applied
until its rho parameter can be estimated and validated chronologically.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import exp, factorial, isfinite


MODEL_VERSION = "soccer-poisson-xg-v1"


@dataclass(frozen=True)
class SoccerProbabilities:
    home_xg: float
    away_xg: float
    home_win: float
    draw: float
    away_win: float
    over_2_5: float
    under_2_5: float
    both_teams_score: float
    model_version: str = MODEL_VERSION


def _poisson_pmf(lam: float, max_goals: int) -> list[float]:
    values = [exp(-lam)]
    for goals in range(1, max_goals + 1):
        values.append(values[-1] * lam / goals)
    # Normalize the truncated tail so the score matrix sums to one.
    total = sum(values)
    return [value / total for value in values]


def predict_scoreline(home_xg: float, away_xg: float, *, max_goals: int = 10) -> SoccerProbabilities:
    """Convert positive finite expected goals into normalized score probabilities."""
    if (not isfinite(home_xg) or not isfinite(away_xg)
            or home_xg <= 0 or away_xg <= 0):
        raise ValueError("expected goals must be finite and > 0")
    if not isinstance(max_goals, int) or max_goals < 5 or max_goals > 20:
        raise ValueError("max_goals must be an integer between 5 and 20")

    home = _poisson_pmf(home_xg, max_goals)
    away = _poisson_pmf(away_xg, max_goals)
    p_home = p_draw = p_away = p_over = p_btts = 0.0
    for hg, ph in enumerate(home):
        for ag, pa in enumerate(away):
            p = ph * pa
            if hg > ag:
                p_home += p
            elif hg == ag:
                p_draw += p
            else:
                p_away += p
            if hg + ag >= 3:
                p_over += p
            if hg > 0 and ag > 0:
                p_btts += p

    return SoccerProbabilities(
        home_xg=float(home_xg), away_xg=float(away_xg),
        home_win=p_home, draw=p_draw, away_win=p_away,
        over_2_5=p_over, under_2_5=1.0 - p_over,
        both_teams_score=p_btts,
    )
