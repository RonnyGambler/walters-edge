"""Modelo de goles (Poisson) para mercados de fútbol: Over/Under y ambos anotan."""
from __future__ import annotations

import math


_TAIL_TOLERANCE = 1e-12


def _validate_lambda(lam: float) -> float:
    value = float(lam)
    if not math.isfinite(value) or value < 0:
        raise ValueError("lambda must be finite and non-negative")
    return value


def _poisson_probabilities(lam: float, maxg: int | None = None) -> list[float]:
    """Return Poisson masses, extending the default range until the tail is negligible."""
    lam = _validate_lambda(lam)
    if maxg is not None and (isinstance(maxg, bool) or not isinstance(maxg, int) or maxg < 0):
        raise ValueError("maxg must be a non-negative integer or None")

    probs = [math.exp(-lam)]
    if maxg is not None:
        for k in range(1, maxg + 1):
            probs.append(probs[-1] * lam / k)
        return probs

    cumulative = probs[0]
    k = 0
    # The recurrence is stable for realistic scoring rates and avoids a fixed
    # score ceiling that silently drops a material part of the distribution.
    while 1.0 - cumulative > _TAIL_TOLERANCE:
        k += 1
        probs.append(probs[-1] * lam / k)
        cumulative += probs[-1]
        if k > max(1000, int(lam + 100 * math.sqrt(lam + 1) + 100)):
            raise ValueError("could not bound Poisson tail")
    return probs


def pmf(k: int, lam: float) -> float:
    if isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise ValueError("k must be a non-negative integer")
    lam = _validate_lambda(lam)
    return math.exp(-lam) * lam ** k / math.factorial(k)


def score_matrix(lh: float, la: float, maxg: int | None = None) -> list:
    """Independent home/away score matrix; default truncation leaves <=1e-12 tail per team."""
    home = _poisson_probabilities(lh, maxg)
    away = _poisson_probabilities(la, maxg)
    return [[home[i] * away[j] for j in range(len(away))] for i in range(len(home))]


def expected_goals(home_xg_for: float, home_xg_against: float, away_xg_for: float, away_xg_against: float,
                   home_boost: float = 1.08) -> tuple:
    """Goles esperados mezclando ataque propio y defensa rival (promedios de xG recientes)."""
    values = (home_xg_for, home_xg_against, away_xg_for, away_xg_against, home_boost)
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in values):
        raise ValueError("xG inputs and home_boost must be finite numbers")
    if any(v < 0 for v in values[:4]) or home_boost <= 0:
        raise ValueError("xG inputs must be non-negative and home_boost must be positive")
    lh = (home_xg_for + away_xg_against) / 2 * home_boost
    la = (away_xg_for + home_xg_against) / 2 / home_boost
    return max(0.05, lh), max(0.05, la)


def over_prob(lh: float, la: float, line: float = 2.5) -> float:
    if isinstance(line, bool) or not isinstance(line, (int, float)) or not math.isfinite(float(line)):
        raise ValueError("line must be a finite number")
    matrix = score_matrix(lh, la)
    return sum(matrix[i][j] for i in range(len(matrix)) for j in range(len(matrix[i])) if i + j > line)


def btts_prob(lh: float, la: float) -> float:
    lh, la = _validate_lambda(lh), _validate_lambda(la)
    return (1 - math.exp(-lh)) * (1 - math.exp(-la))


def result_probs(lh: float, la: float) -> tuple:
    matrix = score_matrix(lh, la)
    home = sum(matrix[i][j] for i in range(len(matrix)) for j in range(len(matrix[i])) if i > j)
    draw = sum(matrix[i][i] for i in range(min(len(matrix), len(matrix[0]))))
    away = sum(matrix[i][j] for i in range(len(matrix)) for j in range(len(matrix[i])) if i < j)
    return home, draw, away
