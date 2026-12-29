"""Selective, bounded API-Football statistics enrichment.

The worker is deliberately callable-only: it does not schedule itself or alter
the live prediction cycle. The caller owns and commits the DB transaction.
"""
from __future__ import annotations

import datetime as dt
import math

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from ..ingest.api_football import ApiFootball
from ..ingest.base import SourceError
from ..models import FixtureStatsSync, Match, Team, TeamStat, now

PROVIDER = "api_football"
COMPLETE = "complete"
PROVIDER_OMITTED = "provider_omitted"
FAILED = "failed"
PARTIAL = "partial"
OMISSION_RETRY = dt.timedelta(days=7)
MAX_RETRY = dt.timedelta(hours=24)


def _utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _season(kickoff: dt.datetime) -> str:
    return str(kickoff.year if kickoff.month >= 7 else kickoff.year - 1)


def _valid_xg(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def _valid_count(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0 and float(value).is_integer()


def _retry_delay(attempts: int) -> dt.timedelta:
    # 1h, 2h, 4h ... capped at one day; provider-confirmed omissions are slower.
    return min(dt.timedelta(hours=2 ** max(0, attempts - 1)), MAX_RETRY)


def _state(db: Session, match: Match, league: str, season: str) -> FixtureStatsSync:
    row = db.scalar(
        select(FixtureStatsSync)
        .where(FixtureStatsSync.provider == PROVIDER, FixtureStatsSync.fixture_id == match.fixture_id)
        .with_for_update()
    )
    if row is None:
        # The caller already holds the canonical Match row lock. Insert directly
        # into its transaction: a nested SAVEPOINT can become SQLite's outermost
        # transaction and survive a later Session.rollback() in legacy mode.
        row = FixtureStatsSync(
            provider=PROVIDER, fixture_id=match.fixture_id, match_id=match.id,
            league=league, season=season, status="pending",
        )
        db.add(row)
        db.flush()
    elif row.match_id != match.id or row.league != league:
        raise ValueError("fixture statistics state conflicts with canonical match identity")
    return row


def _identity_matches(row: TeamStat, match: Match, *, team_id: int, opponent: str, venue: str) -> bool:
    return (
        row.team_id == team_id
        and row.fixture_id == match.fixture_id
        and row.date == match.kickoff
        and row.venue == venue
        and row.opponent == opponent
        and row.gf == (match.home_score if venue == "H" else match.away_score)
        and row.ga == (match.away_score if venue == "H" else match.home_score)
        and row.source == PROVIDER
    )


def _upsert_pair(db: Session, match: Match, home: Team, away: Team, stats: dict, observed_at: dt.datetime) -> tuple[bool, bool]:
    if not isinstance(stats, dict):
        raise ValueError("provider statistics payload must be a team-ID mapping")
    if home.api_id is None or away.api_id is None or home.api_id == away.api_id:
        raise ValueError("canonical fixture is missing distinct provider team IDs")
    home_data, away_data = stats.get(home.api_id), stats.get(away.api_id)
    omitted = not isinstance(home_data, dict) or not isinstance(away_data, dict)
    home_data = home_data if isinstance(home_data, dict) else {}
    away_data = away_data if isinstance(away_data, dict) else {}

    rows = {
        home.id: db.scalar(select(TeamStat).where(TeamStat.team_id == home.id, TeamStat.fixture_id == match.fixture_id)),
        away.id: db.scalar(select(TeamStat).where(TeamStat.team_id == away.id, TeamStat.fixture_id == match.fixture_id)),
    }
    specs = (
        (home, away, "H", home_data, away_data),
        (away, home, "A", away_data, home_data),
    )
    # Validate both existing rows before changing either one.
    for team, opponent, venue, _mine, _theirs in specs:
        row = rows[team.id]
        if row is not None and not _identity_matches(
            row, match, team_id=team.id, opponent=opponent.name, venue=venue
        ):
            raise ValueError("stored TeamStat identity conflicts with canonical fixture")

    xg_available = True
    for team, opponent, venue, mine, theirs in specs:
        row = rows[team.id]
        if row is None:
            row = TeamStat(
                team_id=team.id, fixture_id=match.fixture_id, date=match.kickoff,
                venue=venue, opponent=opponent.name,
                gf=match.home_score if venue == "H" else match.away_score,
                ga=match.away_score if venue == "H" else match.home_score,
                source=PROVIDER, updated_at=observed_at,
            )
            db.add(row)
            rows[team.id] = row

        own_xg, opp_xg = mine.get("xg"), theirs.get("xg")
        if _valid_xg(own_xg):
            row.xg_for = float(own_xg)
        else:
            xg_available = False
        if _valid_xg(opp_xg):
            row.xg_against = float(opp_xg)
        else:
            xg_available = False
        for field in ("corners", "cards"):
            value = mine.get(field)
            if _valid_count(value):
                setattr(row, field, int(value))
        row.source = PROVIDER
        row.updated_at = observed_at

    db.flush()
    complete = all(
        row is not None and _valid_xg(row.xg_for) and _valid_xg(row.xg_against)
        for row in rows.values()
    )
    return complete, omitted or not xg_available


def sync_fixture_stats(
    db: Session,
    *,
    league: str,
    season: int | str,
    max_fixtures: int = 10,
    api: ApiFootball | None = None,
    at: dt.datetime | None = None,
    before: dt.datetime | None = None,
    team_ids: tuple[int, ...] | list[int] | None = None,
) -> dict:
    """Enrich up to max_fixtures eligible final fixtures, optionally scoped to target teams.

    The caller must commit after return. A rollback undoes both TeamStat writes
    and retry-state transitions. Failed calls use bounded exponential backoff;
    confirmed provider omissions are retried after seven days, not every cycle.
    """
    if not isinstance(max_fixtures, int) or isinstance(max_fixtures, bool) or max_fixtures < 1 or max_fixtures > 100:
        raise ValueError("max_fixtures must be between 1 and 100")
    stamp = _utc(at) if at is not None else now()
    season_text = str(season)
    if team_ids is not None:
        if (not isinstance(team_ids, (tuple, list)) or not team_ids
                or any(not isinstance(team_id, int) or isinstance(team_id, bool) or team_id <= 0
                       for team_id in team_ids)
                or len(set(team_ids)) != len(team_ids)):
            raise ValueError("team_ids must contain distinct positive integer team IDs")
    provider = api or ApiFootball()
    counts = {
        "checked": 0, "fetched": 0, "complete": 0, "provider_omitted": 0,
        "failed": 0, "skipped": 0,
    }

    HomeTeam = aliased(Team)
    AwayTeam = aliased(Team)
    stmt = (
        select(Match, HomeTeam, AwayTeam)
        .join(HomeTeam, Match.home_id == HomeTeam.id)
        .join(AwayTeam, Match.away_id == AwayTeam.id)
        .where(
            Match.sport == "SOC", Match.league == league, Match.status == "final",
            Match.ext_id.like("af-%"), Match.fixture_id.is_not(None), Match.fixture_id > 0,
            Match.home_score.is_not(None), Match.away_score.is_not(None),
            Match.kickoff >= dt.datetime(int(season_text), 7, 1, tzinfo=dt.timezone.utc),
            Match.kickoff < dt.datetime(int(season_text) + 1, 7, 1, tzinfo=dt.timezone.utc),
        )
    )
    if before is not None:
        stmt = stmt.where(Match.kickoff < _utc(before))
    if team_ids is not None:
        stmt = stmt.where(or_(Match.home_id.in_(team_ids), Match.away_id.in_(team_ids)))
    candidates = db.execute(
        stmt.order_by(Match.kickoff.desc(), Match.fixture_id.desc())
    ).all()

    # A provider fixture ID must resolve to exactly one canonical local Match.
    # Do not silently enrich whichever duplicate happens to sort first.
    fixture_counts: dict[int, int] = {}
    for candidate, _home_join, _away_join in candidates:
        fixture_counts[candidate.fixture_id] = fixture_counts.get(candidate.fixture_id, 0) + 1

    seen_fixture_ids = set()
    processed = 0
    for match, _home_join, _away_join in candidates:
        if match.fixture_id in seen_fixture_ids:
            continue
        seen_fixture_ids.add(match.fixture_id)
        if fixture_counts[match.fixture_id] > 1:
            counts["skipped"] += 1
            continue
        if processed >= max_fixtures:
            break
        # Lock the canonical match row before claiming its per-fixture state.
        match = db.scalar(select(Match).where(Match.id == match.id).with_for_update())
        if match is None:
            continue
        home, away = db.get(Team, match.home_id), db.get(Team, match.away_id)
        if home is None or away is None:
            continue
        state = _state(db, match, league, season_text)
        # Existing paired xG is authoritative; validate it before retry gating
        # so externally repaired/deleted rows can recover from stale ledger state.
        existing = [
            db.scalar(select(TeamStat).where(TeamStat.team_id == team.id, TeamStat.fixture_id == match.fixture_id))
            for team in (home, away)
        ]
        identities_valid = (
            existing[0] is not None
            and _identity_matches(existing[0], match, team_id=home.id, opponent=away.name, venue="H")
            and existing[1] is not None
            and _identity_matches(existing[1], match, team_id=away.id, opponent=home.name, venue="A")
        )
        if identities_valid and all(
            _valid_xg(row.xg_for) and _valid_xg(row.xg_against) for row in existing
        ):
            state.status = COMPLETE
            state.provider_omitted = False
            state.last_success_at = stamp
            state.next_retry_at = None
            state.error = None
            state.updated_at = stamp
            counts["skipped"] += 1
            continue
        if state.next_retry_at is not None and _utc(state.next_retry_at) > _utc(stamp):
            counts["skipped"] += 1
            continue

        processed += 1
        counts["checked"] += 1
        state.attempts += 1
        state.last_attempt_at = stamp
        state.updated_at = stamp
        if home.api_id is None or away.api_id is None or home.api_id == away.api_id:
            state.status = FAILED
            state.provider_omitted = False
            state.error = "canonical fixture is missing distinct provider team IDs"
            state.next_retry_at = stamp + _retry_delay(state.attempts)
            counts["failed"] += 1
            continue
        try:
            payload = provider.fixture_stats(match.fixture_id)
            complete, omitted = _upsert_pair(db, match, home, away, payload, stamp)
            counts["fetched"] += 1
            state.provider_omitted = omitted
            state.error = None
            if complete:
                state.status = COMPLETE
                state.last_success_at = stamp
                state.next_retry_at = None
                counts["complete"] += 1
            else:
                state.status = PROVIDER_OMITTED if omitted else PARTIAL
                state.next_retry_at = stamp + (OMISSION_RETRY if omitted else dt.timedelta(hours=1))
                counts["provider_omitted" if omitted else "failed"] += 1
        except SourceError as exc:
            state.status = FAILED
            state.provider_omitted = False
            state.error = str(exc)[:500]
            budget_exhausted = "presupuesto diario agotado" in str(exc).lower()
            state.next_retry_at = stamp + (
                dt.timedelta(days=1) if budget_exhausted else _retry_delay(state.attempts)
            )
            counts["failed"] += 1
            if budget_exhausted:
                # Stop the batch; every subsequent provider request would fail too.
                break
        except ValueError as exc:
            state.status = FAILED
            state.provider_omitted = False
            state.error = str(exc)[:500]
            state.next_retry_at = stamp + _retry_delay(state.attempts)
            counts["failed"] += 1
        state.updated_at = stamp

    return {**counts, "provider": PROVIDER, "league": league, "season": season_text}
