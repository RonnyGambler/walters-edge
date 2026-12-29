"""Chronological, stake-free walk-forward evaluation for the SOC xG shadow model."""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from .soccer_score_model import predict_scoreline
from .soccer_xg import SoccerXGEngine
from .soccer_xg_data import load_verified_league_xg, load_verified_team_xg

UTC = dt.timezone.utc


def _utc(value: dt.datetime) -> dt.datetime:
    if not isinstance(value, dt.datetime):
        raise ValueError("evaluation boundaries must be datetimes")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _positive_int(value, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True)
class SoccerWalkForwardFixture:
    match_id: int
    fixture_id: int
    cutoff: dt.datetime
    home_xg: float
    away_xg: float
    p_home: float
    p_draw: float
    p_away: float
    outcome: str
    brier_score: float
    log_loss: float


@dataclass(frozen=True)
class SoccerWalkForwardReport:
    league: str
    start: dt.datetime
    end: dt.datetime
    evaluated: int
    skipped: int
    mean_brier: float | None
    mean_log_loss: float | None
    fixtures: tuple[SoccerWalkForwardFixture, ...]
    engine_version: str = "soccer-xg-baseline-v0+soccer-poisson-xg-v1"
    data_sources: tuple[str, ...] = ("api_football",)
    availability_policy: str = "final_match_and_both_team_stats_date_and_updated_at_before_target_kickoff"
    invalid_targets: int = 0


def evaluate_soccer_walk_forward(db, league: str, start: dt.datetime, end: dt.datetime, *,
                                 max_fixtures: int = 500,
                                 lookback_days: int = 420,
                                 team_limit: int = 10,
                                 min_team_matches: int = 5,
                                 min_league_fixtures: int = 30) -> SoccerWalkForwardReport:
    """Evaluate final matches using only verified observations available pre-kickoff.

    The evaluator is read-only: it does not persist predictions, call providers,
    compare against market odds, calibrate probabilities, or assign stakes.
    """
    from sqlalchemy import func, select
    from sqlalchemy.orm import aliased
    from ..models import Match, Team

    if not isinstance(league, str) or not league.strip():
        raise ValueError("league must be a non-empty string")
    _positive_int(max_fixtures, "max_fixtures")
    _positive_int(lookback_days, "lookback_days")
    _positive_int(team_limit, "team_limit")
    _positive_int(min_team_matches, "min_team_matches")
    _positive_int(min_league_fixtures, "min_league_fixtures")
    first, last = _utc(start), _utc(end)
    if first >= last:
        raise ValueError("start must be earlier than end")

    target_scope = (
        Match.sport == "SOC",
        Match.league == league,
        Match.status == "final",
        Match.kickoff >= first,
        Match.kickoff < last,
    )
    # Find duplicate provider IDs across the full requested window before
    # applying max_fixtures. Otherwise a duplicate just beyond the SQL limit
    # could make the first row look unique and enter the evaluation.
    duplicate_fixture_ids = db.scalars(
        select(Match.fixture_id)
        .where(*target_scope, Match.fixture_id.is_not(None))
        .group_by(Match.fixture_id)
        .having(func.count(Match.id) > 1)
    ).all()
    # Count malformed targets across the full requested window, not only
    # the capped evaluation slice. Otherwise rows with no provider identity or
    # missing final scores silently disappear from the report denominator.
    missing_fixture_ids = db.scalar(
        select(func.count(Match.id)).where(
            *target_scope, Match.fixture_id.is_(None),
        )
    ) or 0
    incomplete_score_fixture_ids = set(db.scalars(
        select(Match.fixture_id)
        .where(
            *target_scope,
            Match.fixture_id.is_not(None),
            Match.fixture_id.not_in(duplicate_fixture_ids),
            (Match.home_score.is_(None) | Match.away_score.is_(None)),
        )
        .group_by(Match.fixture_id)
    ).all())
    malformed_target_fixture_ids = set(db.scalars(
        select(Match.fixture_id)
        .where(
            *target_scope,
            Match.fixture_id.is_not(None),
            Match.fixture_id.not_in(duplicate_fixture_ids),
            Match.home_score.is_not(None),
            Match.away_score.is_not(None),
            (
                (Match.home_score < 0)
                | (Match.away_score < 0)
                | (Match.home_id == Match.away_id)
            ),
        )
        .group_by(Match.fixture_id)
    ).all())
    # A SOC fixture linked to a team from another sport is an invalid target,
    # not merely a fixture with insufficient historical xG. Count it across
    # the complete requested window before applying max_fixtures.
    home_team, away_team = aliased(Team), aliased(Team)
    cross_sport_fixture_ids = set(db.scalars(
        select(Match.fixture_id)
        .join(home_team, home_team.id == Match.home_id)
        .join(away_team, away_team.id == Match.away_id)
        .where(
            *target_scope,
            Match.fixture_id.is_not(None),
            Match.fixture_id.not_in(duplicate_fixture_ids),
            (home_team.sport != "SOC") | (away_team.sport != "SOC"),
        )
        .group_by(Match.fixture_id)
    ).all())

    matches = db.scalars(
        select(Match)
        .join(home_team, home_team.id == Match.home_id)
        .join(away_team, away_team.id == Match.away_id)
        .where(
            *target_scope,
            Match.fixture_id.is_not(None),
            Match.home_score.is_not(None),
            Match.away_score.is_not(None),
            Match.home_score >= 0,
            Match.away_score >= 0,
            Match.home_id != Match.away_id,
            Match.fixture_id.not_in(duplicate_fixture_ids),
            home_team.sport == "SOC",
            away_team.sport == "SOC",
        ).order_by(Match.kickoff, Match.id).limit(max_fixtures)
    ).all()

    # Count invalid identities and malformed target groups over the complete
    # requested window, before max_fixtures limits the evaluable sample.
    invalid_targets = (
        len(duplicate_fixture_ids)
        + int(missing_fixture_ids)
        + len(incomplete_score_fixture_ids)
        + len(malformed_target_fixture_ids - incomplete_score_fixture_ids)
        + len(cross_sport_fixture_ids - incomplete_score_fixture_ids
              - malformed_target_fixture_ids)
    )
    valid_matches = matches

    engine = SoccerXGEngine(min_matches=min_team_matches)
    evaluated: list[SoccerWalkForwardFixture] = []
    skipped = invalid_targets
    for match in valid_matches:
        cutoff = _utc(match.kickoff)
        baseline = load_verified_league_xg(
            db, league, cutoff, lookback_days=lookback_days,
            min_fixtures=min_league_fixtures,
        )
        if baseline is None:
            skipped += 1
            continue
        home_rows = load_verified_team_xg(
            db, match.home_id, cutoff, lookback_days=lookback_days,
            limit=team_limit,
        )
        away_rows = load_verified_team_xg(
            db, match.away_id, cutoff, lookback_days=lookback_days,
            limit=team_limit,
        )
        if len(home_rows) < min_team_matches or len(away_rows) < min_team_matches:
            skipped += 1
            continue
        ratings = engine.fit(
            [*home_rows, *away_rows],
            as_of=cutoff,
            league_xg=baseline.league_xg,
        )
        try:
            home_xg, away_xg = engine.expected_goals(
                ratings, match.home_id, match.away_id,
                home_multiplier=baseline.home_multiplier,
            )
            probabilities = predict_scoreline(home_xg, away_xg)
        except ValueError:
            skipped += 1
            continue

        if match.home_score > match.away_score:
            outcome, actual = "home", (1.0, 0.0, 0.0)
        elif match.home_score == match.away_score:
            outcome, actual = "draw", (0.0, 1.0, 0.0)
        else:
            outcome, actual = "away", (0.0, 0.0, 1.0)
        predicted = (probabilities.home_win, probabilities.draw, probabilities.away_win)
        brier = sum((p - y) ** 2 for p, y in zip(predicted, actual))
        actual_probability = predicted[("home", "draw", "away").index(outcome)]
        log_loss = -math.log(max(actual_probability, 1e-15))
        evaluated.append(SoccerWalkForwardFixture(
            match_id=match.id,
            fixture_id=match.fixture_id,
            cutoff=cutoff,
            home_xg=home_xg,
            away_xg=away_xg,
            p_home=predicted[0],
            p_draw=predicted[1],
            p_away=predicted[2],
            outcome=outcome,
            brier_score=brier,
            log_loss=log_loss,
        ))

    count = len(evaluated)
    return SoccerWalkForwardReport(
        league=league,
        start=first,
        end=last,
        evaluated=count,
        skipped=skipped,
        mean_brier=(sum(row.brier_score for row in evaluated) / count) if count else None,
        mean_log_loss=(sum(row.log_loss for row in evaluated) / count) if count else None,
        fixtures=tuple(evaluated),
        invalid_targets=invalid_targets,
    )
