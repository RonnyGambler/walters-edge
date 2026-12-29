"""Baseline xG ratings for soccer.

This module is deliberately not wired into production predictions yet.
It provides a leakage-safe, testable first step for the sport-specific engine.
Attack and concession strengths are ratios around 1.0; values are shrunk
towards the league mean until a team has accumulated enough observations.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp, isfinite
from numbers import Real
from typing import Iterable


MODEL_VERSION = "soccer-xg-baseline-v0"


@dataclass(frozen=True)
class XGObservation:
    team_id: int
    fixture_id: int
    played_at: datetime
    xg_for: float
    xg_against: float


@dataclass(frozen=True)
class TeamXGRating:
    attack: float
    concession: float
    matches: int
    effective_weight: float


@dataclass(frozen=True)
class SoccerXGRatings:
    as_of: datetime
    league_xg: float
    teams: dict[int, TeamXGRating]
    model_version: str = MODEL_VERSION


class SoccerXGEngine:
    """Recency-weighted, mean-shrunk xG baseline; not a calibrated probability model."""

    def __init__(self, *, min_matches: int = 5, half_life_days: float = 180.0,
                 prior_strength: float = 5.0) -> None:
        if (isinstance(min_matches, bool) or not isinstance(min_matches, int) or min_matches < 1
                or isinstance(half_life_days, bool) or not isinstance(half_life_days, Real)
                or not isfinite(half_life_days) or half_life_days <= 0
                or isinstance(prior_strength, bool) or not isinstance(prior_strength, Real)
                or not isfinite(prior_strength) or prior_strength < 0):
            raise ValueError("invalid xG engine configuration")
        self.min_matches = min_matches
        self.half_life_days = half_life_days
        self.prior_strength = prior_strength

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise ValueError("as_of/played_at must be a datetime")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def fit(self, observations: Iterable[XGObservation], *, as_of: datetime,
            league_xg: float) -> SoccerXGRatings:
        cutoff = self._utc(as_of)
        if (isinstance(league_xg, bool) or not isinstance(league_xg, Real)
                or not isfinite(league_xg) or league_xg <= 0):
            raise ValueError("league_xg must be a finite positive value")

        seen: set[tuple[int, int]] = set()
        grouped: dict[int, list[tuple[float, float, float]]] = {}
        for obs in observations:
            if not isinstance(obs, XGObservation):
                raise ValueError("observations must contain XGObservation values")
            if (isinstance(obs.team_id, bool) or not isinstance(obs.team_id, int)
                    or obs.team_id < 1 or isinstance(obs.fixture_id, bool)
                    or not isinstance(obs.fixture_id, int) or obs.fixture_id < 1):
                raise ValueError("team_id and fixture_id must be positive integers")
            key = (obs.team_id, obs.fixture_id)
            if key in seen:
                raise ValueError("duplicate team/fixture xG observation")
            seen.add(key)
            played_at = self._utc(obs.played_at)
            if played_at >= cutoff:
                continue
            if (isinstance(obs.xg_for, bool) or isinstance(obs.xg_against, bool)
                    or not isinstance(obs.xg_for, Real)
                    or not isinstance(obs.xg_against, Real)):
                continue
            xg_for, xg_against = float(obs.xg_for), float(obs.xg_against)
            if (not isfinite(xg_for) or not isfinite(xg_against)
                    or xg_for < 0 or xg_against < 0):
                continue
            age_days = max(0.0, (cutoff - played_at).total_seconds() / 86400.0)
            weight = exp(-0.6931471805599453 * age_days / self.half_life_days)
            grouped.setdefault(obs.team_id, []).append(
                (xg_for, xg_against, weight)
            )

        ratings: dict[int, TeamXGRating] = {}
        for team_id, rows in grouped.items():
            if len(rows) < self.min_matches:
                continue
            total_weight = sum(row[2] for row in rows)
            if total_weight <= 0:
                continue
            raw_for = sum(xgf * weight for xgf, _, weight in rows) / total_weight
            raw_against = sum(xga * weight for _, xga, weight in rows) / total_weight
            shrink = total_weight / (total_weight + self.prior_strength)
            mean_for = league_xg + shrink * (raw_for - league_xg)
            mean_against = league_xg + shrink * (raw_against - league_xg)
            ratings[team_id] = TeamXGRating(
                attack=mean_for / league_xg,
                concession=mean_against / league_xg,
                matches=len(rows),
                effective_weight=total_weight,
            )
        return SoccerXGRatings(as_of=cutoff, league_xg=league_xg, teams=ratings)

    @staticmethod
    def expected_goals(ratings: SoccerXGRatings, home_id: int, away_id: int,
                       *, home_multiplier: float = 1.08) -> tuple[float, float]:
        if (isinstance(home_multiplier, bool) or not isinstance(home_multiplier, Real)
                or not isfinite(home_multiplier) or home_multiplier <= 0):
            raise ValueError("home_multiplier must be finite and positive")
        if (isinstance(home_id, bool) or not isinstance(home_id, int) or home_id < 1
                or isinstance(away_id, bool) or not isinstance(away_id, int) or away_id < 1):
            raise ValueError("team IDs must be positive integers")
        home = ratings.teams.get(home_id)
        away = ratings.teams.get(away_id)
        if home is None or away is None:
            raise ValueError("both teams need sufficient pre-match xG history")
        home_lambda = ratings.league_xg * home.attack * away.concession * home_multiplier
        away_lambda = ratings.league_xg * away.attack * home.concession
        return home_lambda, away_lambda
