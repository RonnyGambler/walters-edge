"""Verified historical xG observations joined to completed API-Football fixtures."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
import math
import unicodedata
import re

from .soccer_xg import XGObservation


UTC = dt.timezone.utc


def _utc(value: dt.datetime) -> dt.datetime:
    if not isinstance(value, dt.datetime):
        raise ValueError("kickoff must be a datetime")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _positive_int(value, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _name(value: str | None) -> str:
    value = "".join(c for c in unicodedata.normalize("NFD", value or "") if unicodedata.category(c) != "Mn")
    tokens = re.sub(r"[^a-zA-Z0-9 ]", " ", value).lower().split()
    return " ".join(t for t in tokens if t not in {"fc", "cf", "afc", "sc", "club"})


def _same_name(actual: str | None, *expected: str | None) -> bool:
    a = _name(actual)
    return bool(a) and any(a == _name(e) for e in expected if _name(e))


def _valid_xg(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def load_verified_team_xg(db, team_id: int, kickoff: dt.datetime, *, lookback_days: int = 420,
                          limit: int = 10) -> list[XGObservation]:
    """Return only paired, source-verified xG rows tied to final matches before kickoff."""
    from sqlalchemy import select
    from sqlalchemy.orm import aliased
    from ..models import Match, Team, TeamStat

    _positive_int(team_id, "team_id")
    _positive_int(lookback_days, "lookback_days")
    _positive_int(limit, "limit")
    target = _utc(kickoff)
    since = target - dt.timedelta(days=lookback_days)
    home_team, away_team = aliased(Team), aliased(Team)
    stmt = (
        select(TeamStat, Match, Team, home_team, away_team)
        .join(Match, TeamStat.fixture_id == Match.fixture_id)
        .join(Team, Team.id == TeamStat.team_id)
        .join(home_team, home_team.id == Match.home_id)
        .join(away_team, away_team.id == Match.away_id)
        .where(
            TeamStat.team_id == team_id,
            Team.sport == "SOC",
            home_team.sport == "SOC",
            away_team.sport == "SOC",
            Match.sport == "SOC",
            Match.status == "final",
            Match.fixture_id.is_not(None),
            Match.home_score.is_not(None),
            Match.away_score.is_not(None),
            Match.kickoff >= since,
            Match.kickoff < target,
            TeamStat.date >= since,
            TeamStat.date < target,
            TeamStat.updated_at < target,
        )
        .order_by(Match.kickoff.desc())
    )
    joined = db.execute(stmt).all()
    grouped = {}
    for row in joined:
        stat, match, team, home, away = row
        grouped.setdefault(match.fixture_id, []).append((stat, match, team, home, away))

    observations = []
    for fixture_id, candidates in grouped.items():
        # A fixture ID resolving to multiple Match rows is ambiguous; fail closed.
        if fixture_id is None or len(candidates) != 1:
            continue
        stat, match, team, home, away = candidates[0]
        # The local Match must carry the canonical API-Football crosswalk.
        # A populated fixture_id alone is not proof that ext_id belongs to
        # this provider fixture; legacy/other-provider rows must abstain.
        if match.ext_id != f"af-{fixture_id}":
            continue
        is_home = team_id == match.home_id
        if not is_home and team_id != match.away_id:
            continue
        opponent = away if is_home else home
        counterpart = db.scalar(select(TeamStat).where(
            TeamStat.fixture_id == fixture_id,
            TeamStat.team_id == opponent.id,
            TeamStat.date.is_not(None),
            TeamStat.date >= since,
            TeamStat.date < target,
            TeamStat.updated_at.is_not(None),
            TeamStat.updated_at < target,
        ))
        if counterpart is None:
            continue
        # Both provider team-stat rows must reconcile to the canonical final
        # score before either row is admitted as an xG observation.
        expected_for = match.home_score if is_home else match.away_score
        expected_against = match.away_score if is_home else match.home_score
        if (stat.gf != expected_for or stat.ga != expected_against
                or counterpart.gf != expected_against
                or counterpart.ga != expected_for):
            continue
        # The paired row must also have been available at the target cutoff.
        # Filtering only the selected team's row would admit a later correction
        # from the opponent into an otherwise historical feature snapshot.
        if _utc(counterpart.updated_at) >= target:
            continue
        counterpart_time = _utc(counterpart.date)
        if counterpart_time < since or counterpart_time >= target:
            continue

        expected_venue = "H" if is_home else "A"
        opposite_venue = "A" if is_home else "H"
        match_time = _utc(match.kickoff)
        stat_time = _utc(stat.date)
        if abs((stat_time - match_time).total_seconds()) > 86400:
            continue
        if abs((counterpart_time - match_time).total_seconds()) > 86400:
            continue
        if stat.venue != expected_venue or counterpart.venue != opposite_venue:
            continue
        if not _same_name(stat.opponent, opponent.name, opponent.short):
            continue
        if not _same_name(counterpart.opponent, team.name, team.short):
            continue
        if stat.source != "api_football" or counterpart.source != "api_football":
            continue
        if not all(_valid_xg(v) for v in (stat.xg_for, stat.xg_against,
                                         counterpart.xg_for, counterpart.xg_against)):
            continue
        observations.append(XGObservation(
            team_id=team_id,
            fixture_id=fixture_id,
            played_at=match_time,
            xg_for=float(stat.xg_for),
            xg_against=float(stat.xg_against),
        ))

    observations.sort(key=lambda item: item.played_at, reverse=True)
    return observations[:limit]


@dataclass(frozen=True)
class LeagueXGBaseline:
    league: str
    as_of: dt.datetime
    fixtures: int
    home_xg: float
    away_xg: float
    league_xg: float
    home_multiplier: float
    fixture_ids: tuple[int, ...] = ()


def load_verified_league_xg(db, league: str, kickoff: dt.datetime, *,
                            lookback_days: int = 420, min_fixtures: int = 30) -> LeagueXGBaseline | None:
    """Estimate league scoring baseline and home effect from paired, verified prior fixtures.

    Returns None when the league lacks enough trustworthy observations. It never
    falls back to a global league average or a hard-coded home advantage.
    """
    from sqlalchemy import select
    from sqlalchemy.orm import aliased
    from ..models import Match, TeamStat, Team

    if not isinstance(league, str) or not league.strip():
        raise ValueError("league must be a non-empty string")
    _positive_int(min_fixtures, "min_fixtures")
    _positive_int(lookback_days, "lookback_days")
    target = _utc(kickoff)
    since = target - dt.timedelta(days=lookback_days)
    home_team, away_team = aliased(Team), aliased(Team)
    stmt = (
        select(TeamStat, Match, home_team, away_team)
        .join(Match, TeamStat.fixture_id == Match.fixture_id)
        .join(home_team, home_team.id == Match.home_id)
        .join(away_team, away_team.id == Match.away_id)
        .where(
            Match.sport == "SOC", Match.league == league,
            home_team.sport == "SOC", away_team.sport == "SOC",
            Match.status == "final", Match.fixture_id.is_not(None),
            Match.home_score.is_not(None), Match.away_score.is_not(None),
            Match.kickoff >= since, Match.kickoff < target,
            TeamStat.date >= since, TeamStat.date < target,
            TeamStat.updated_at < target,
        )
        .order_by(Match.kickoff.desc())
    )
    rows = db.execute(stmt).all()
    by_match: dict[int, list[tuple]] = {}
    fixture_matches: dict[int, set[int]] = {}
    for stat, match, home, away in rows:
        by_match.setdefault(match.id, []).append((stat, match, home, away))
        fixture_matches.setdefault(match.fixture_id, set()).add(match.id)

    home_values: list[float] = []
    away_values: list[float] = []
    fixture_ids: list[int] = []
    for match_id, candidates in by_match.items():
        if len(candidates) != 2:
            continue
        stat_a, match, home, away = candidates[0]
        # Only canonical API-Football fixture identities may feed this model.
        if match.ext_id != f"af-{match.fixture_id}":
            continue
        stat_b = candidates[1][0]
        if fixture_matches.get(match.fixture_id) != {match_id}:
            continue
        stats = {stat_a.team_id: stat_a, stat_b.team_id: stat_b}
        hs, aws = stats.get(match.home_id), stats.get(match.away_id)
        if hs is None or aws is None:
            continue
        played = _utc(match.kickoff)
        if abs((_utc(hs.date) - played).total_seconds()) > 86400:
            continue
        if abs((_utc(aws.date) - played).total_seconds()) > 86400:
            continue
        if hs.venue != "H" or aws.venue != "A":
            continue
        if (hs.gf != match.home_score or hs.ga != match.away_score
                or aws.gf != match.away_score or aws.ga != match.home_score):
            continue
        if not _same_name(hs.opponent, away.name, away.short):
            continue
        if not _same_name(aws.opponent, home.name, home.short):
            continue
        if hs.source != "api_football" or aws.source != "api_football":
            continue
        if not all(_valid_xg(v) for v in (hs.xg_for, hs.xg_against, aws.xg_for, aws.xg_against)):
            continue
        home_values.append(float(hs.xg_for))
        away_values.append(float(aws.xg_for))
        fixture_ids.append(int(match.fixture_id))

    if len(home_values) < min_fixtures:
        return None
    home_mean = sum(home_values) / len(home_values)
    away_mean = sum(away_values) / len(away_values)
    league_mean = (home_mean + away_mean) / 2.0
    if not all(math.isfinite(v) and v > 0 for v in (home_mean, away_mean, league_mean)):
        return None
    # Shrink the home effect towards neutral until a larger league sample exists.
    # Thirty prior-equivalent fixtures is an explicit conservative prior, not a
    # claim that the observed raw ratio is already stable.
    home_effect_weight = len(home_values) / (len(home_values) + 30.0)
    shrunk_home_multiplier = math.exp(
        home_effect_weight * math.log(home_mean / away_mean)
    )
    return LeagueXGBaseline(
        league=league, as_of=target, fixtures=len(home_values),
        home_xg=home_mean, away_xg=away_mean, league_xg=league_mean,
        home_multiplier=shrunk_home_multiplier,
        fixture_ids=tuple(fixture_ids),
    )
