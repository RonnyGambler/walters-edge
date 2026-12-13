"""Modelo de goles (Poisson) para mercados de fútbol: Over/Under y ambos anotan (BTTS)."""
from __future__ import annotations

import math


def pmf(k: int, lam: float) -> float:
    return math.exp(-lam) * lam ** k / math.factorial(k)


def score_matrix(lh: float, la: float, maxg: int = 10) -> list:
    return [[pmf(i, lh) * pmf(j, la) for j in range(maxg + 1)] for i in range(maxg + 1)]


def expected_goals(home_xg_for: float, home_xg_against: float, away_xg_for: float, away_xg_against: float,
                   home_boost: float = 1.08) -> tuple:
    """Goles esperados mezclando ataque propio y defensa rival (promedios de xG recientes)."""
    lh = (home_xg_for + away_xg_against) / 2 * home_boost
    la = (away_xg_for + home_xg_against) / 2 / home_boost
    return max(0.05, lh), max(0.05, la)


def over_prob(lh: float, la: float, line: float = 2.5) -> float:
    m = score_matrix(lh, la)
    return sum(m[i][j] for i in range(len(m)) for j in range(len(m)) if i + j > line)


def btts_prob(lh: float, la: float) -> float:
    return (1 - math.exp(-lh)) * (1 - math.exp(-la))


def result_probs(lh: float, la: float) -> tuple:
    m = score_matrix(lh, la)
    n = len(m)
    home = sum(m[i][j] for i in range(n) for j in range(n) if i > j)
    draw = sum(m[i][i] for i in range(n))
    return home, draw, 1 - home - draw
