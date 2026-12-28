"""Verified historical xG observations joined to completed API-Football fixtures."""
from __future__ import annotations

import datetime as dt
import math
import unicodedata
import re

from .soccer_xg import XGObservation


UTC = dt.timezone.utc


def _utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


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
            Match.sport == "SOC",
            Match.status == "final",
            Match.fixture_id.is_not(None),
            Match.home_score.is_not(None),
            Match.away_score.is_not(None),
            Match.kickoff >= since,
            Match.kickoff < target,
            TeamStat.date >= since,
            TeamStat.date < target,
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
        is_home = team_id == match.home_id
        if not is_home and team_id != match.away_id:
            continue
        opponent = away if is_home else home
        counterpart = db.scalar(select(TeamStat).where(
            TeamStat.fixture_id == fixture_id,
            TeamStat.team_id == opponent.id,
        ))
        if counterpart is None:
            continue

        expected_venue = "H" if is_home else "A"
        opposite_venue = "A" if is_home else "H"
        match_time = _utc(match.kickoff)
        stat_time = _utc(stat.date)
        counterpart_time = _utc(counterpart.date)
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
