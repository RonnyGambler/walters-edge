"""Page-at-a-time, transaction-safe API-Football historical fixture backfill."""
from __future__ import annotations

import datetime as dt
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ingest.api_football import ApiFootball
from ..models import HistoricalCorrection, HistoricalSyncState, Match, Team
from .historical_sync import SyncScope, begin_sync, finish_sync, get_or_create_sync_state


PROVIDER = "api_football"
NORMALIZER_VERSION = "api-football-fixtures-v1"
FINAL_STATUSES = {"FT", "AET", "PEN"}


def _team(db: Session, name: str, api_id: int) -> Team:
    # The provider ID is the canonical identity. Never attach a fixture to a
    # same-name local team that is already mapped to a different provider ID.
    provider_matches = db.scalars(
        select(Team).where(Team.sport == "SOC", Team.api_id == api_id).limit(2)
    ).all()
    if len(provider_matches) > 1:
        raise ValueError(
            f"ambiguous team identity for API-Football ID {api_id}: "
            "multiple SOC teams are mapped to the same provider ID"
        )
    if provider_matches:
        team = provider_matches[0]
        name_match = db.scalar(
            select(Team).where(Team.sport == "SOC", Team.name == name)
        )
        if name_match is not None and name_match.id != team.id:
            raise ValueError(
                f"team identity conflict for {name!r}: name belongs to team "
                f"{name_match.id}, but API-Football ID {api_id} belongs to team {team.id}"
            )
        return team

    # When the provider ID is not mapped yet, adopt only an exact normalized
    # name or an explicitly approved alias. Fuzzy similarity is not sufficient
    # evidence to bind an authoritative provider ID to a canonical team.
    names = db.scalars(select(Team.name).where(Team.sport == "SOC")).all()
    from ..ingest.names import resolve_team_name
    matched_name, status = resolve_team_name(name, names, threshold=1.0)
    if status == "ambiguous":
        raise ValueError(
            f"ambiguous team identity for API-Football team {name!r}; "
            "refusing to create or attach a canonical team"
        )
    team = (
        db.scalar(select(Team).where(Team.sport == "SOC", Team.name == matched_name))
        if status == "matched" else None
    )
    if team is None:
        team = Team(sport="SOC", name=name, short=name, api_id=api_id)
        db.add(team)
        db.flush()
    elif team.api_id is None:
        team.api_id = api_id
    elif team.api_id != api_id:
        raise ValueError(
            f"team identity conflict for {name!r}: stored API-Football ID "
            f"{team.api_id}, received {api_id}"
        )
    return team


def _upsert_fixture(db: Session, league: str, fixture: dict) -> str:
    fixture_id = fixture["fixture_id"]
    if not isinstance(fixture_id, int) or isinstance(fixture_id, bool) or fixture_id <= 0:
        raise ValueError("fixture contains an invalid API-Football fixture ID")
    home_api_id, away_api_id = fixture.get("home_api_id"), fixture.get("away_api_id")
    if (
        not isinstance(home_api_id, int) or isinstance(home_api_id, bool) or home_api_id <= 0
        or not isinstance(away_api_id, int) or isinstance(away_api_id, bool) or away_api_id <= 0
        or home_api_id == away_api_id
    ):
        raise ValueError("fixture contains invalid or identical API-Football team IDs")
    if not isinstance(fixture.get("home"), str) or not fixture["home"].strip():
        raise ValueError("fixture contains an invalid home team name")
    if not isinstance(fixture.get("away"), str) or not fixture["away"].strip():
        raise ValueError("fixture contains an invalid away team name")
    if fixture["home"].strip() == fixture["away"].strip():
        raise ValueError("fixture home and away team names must differ")
    kickoff = fixture.get("date")
    if not isinstance(kickoff, dt.datetime) or kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("fixture kickoff must be a timezone-aware datetime")
    status = fixture.get("status")
    if not isinstance(status, str) or not status.strip():
        raise ValueError("fixture contains an invalid provider status")
    home_score, away_score = fixture.get("home_goals"), fixture.get("away_goals")
    if status in FINAL_STATUSES and (
        not isinstance(home_score, int) or isinstance(home_score, bool) or home_score < 0
        or not isinstance(away_score, int) or isinstance(away_score, bool) or away_score < 0
    ):
        raise ValueError("final fixture contains invalid or incomplete goal totals")

    ext_id = f"af-{fixture_id}"
    match = db.scalar(
        select(Match).where(Match.league == league, Match.ext_id == ext_id).with_for_update()
    )
    if match is not None and (match.sport != "SOC" or match.fixture_id not in (None, fixture_id)):
        raise ValueError(
            f"fixture identity conflict for API-Football ID {fixture_id}: "
            f"existing match has sport={match.sport!r}, fixture_id={match.fixture_id!r}"
        )
    if match is None:
        # fixture_id is provider-scoped, not a globally safe identity. Never
        # adopt a row owned by another source merely because its numeric ID
        # happens to collide with an API-Football fixture ID.
        collision = db.scalar(
            select(Match).where(
                Match.league == league, Match.fixture_id == fixture_id
            ).with_for_update()
        )
        if collision is not None:
            raise ValueError(
                f"fixture identity conflict for API-Football ID {fixture_id}: "
                f"existing match ext_id={collision.ext_id!r}"
            )
    home = _team(db, fixture["home"].strip(), home_api_id)
    away = _team(db, fixture["away"].strip(), away_api_id)
    if match is not None and (match.home_id != home.id or match.away_id != away.id):
        # An ext_id match alone is not proof that this canonical row belongs to
        # the provider fixture. Team identity is stronger evidence; refuse to
        # silently reassign a historical match to different participants.
        raise ValueError(
            f"fixture identity conflict for API-Football ID {fixture_id}: "
            f"existing match teams=({match.home_id}, {match.away_id}), "
            f"provider teams=({home.id}, {away.id})"
        )
    if match is None:
        match = Match(
            sport="SOC", league=league, ext_id=ext_id,
            home_id=home.id, away_id=away.id, kickoff=kickoff,
        )
        db.add(match)
        outcome = "inserted"
    else:
        outcome = "updated" if (
            match.kickoff != kickoff or match.home_id != home.id or match.away_id != away.id
            or match.fixture_id != fixture_id
        ) else "skipped"
        match.ext_id = ext_id
        match.home_id, match.away_id = home.id, away.id
        match.kickoff = kickoff
    match.fixture_id = fixture_id

    # Never erase a verified result with an incomplete or non-final provider response.
    if status in FINAL_STATUSES and home_score is not None and away_score is not None:
        if match.status == "final" and (
            match.home_score != home_score or match.away_score != away_score
        ):
            # Preserve the verified prior result before applying a provider correction.
            db.add(HistoricalCorrection(
                match_id=match.id,
                provider=PROVIDER,
                provider_fixture_id=str(fixture_id),
                field_name="final_score",
                previous_value={
                    "home_score": match.home_score,
                    "away_score": match.away_score,
                },
                corrected_value={
                    "home_score": home_score,
                    "away_score": away_score,
                },
            ))
        if match.status != "final" or match.home_score != home_score or match.away_score != away_score:
            if outcome == "skipped":
                outcome = "updated"
            match.status = "final"
            match.home_score, match.away_score = home_score, away_score
    elif match.status != "final":
        if match.status != "scheduled":
            if outcome == "skipped":
                outcome = "updated"
            match.status = "scheduled"
    db.flush()
    return outcome


def _scope(league: str, season: int, start_date: dt.date, end_date: dt.date) -> SyncScope:
    # Separate resumable ledger entries allow multiple bounded windows within one season.
    window_key = f"{start_date:%Y%m%d}:{end_date:%Y%m%d}"
    return SyncScope(PROVIDER, "SOC", league, "fixtures", str(season), window_key)


def sync_next_fixture_page(
    db: Session,
    *,
    league: str,
    start_date: dt.date,
    end_date: dt.date,
    season: int,
    api: ApiFootball | None = None,
) -> dict:
    """Persist exactly one API page and its cursor in the caller's transaction.

    The caller must commit the transaction after this function returns. A rollback
    undoes both fixture upserts and cursor advancement, making retry safe.
    """
    if (
        not isinstance(start_date, dt.date) or isinstance(start_date, dt.datetime)
        or not isinstance(end_date, dt.date) or isinstance(end_date, dt.datetime)
    ):
        raise ValueError("fixture backfill bounds must be calendar dates")
    if not isinstance(season, int) or isinstance(season, bool) or season < 2000:
        raise ValueError("fixture backfill season must be a valid start year")
    if not isinstance(league, str) or not league.strip() or len(league) > 64:
        raise ValueError("fixture backfill league must be a non-empty identifier")
    if end_date < start_date:
        raise ValueError("end_date cannot precede start_date")
    scope = _scope(league, season, start_date, end_date)
    state = get_or_create_sync_state(db, scope)
    if state.status == "complete":
        return {"status": "complete", "done": True, "inserted": 0, "updated": 0, "skipped": 0}

    requested_start = dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc)
    requested_end = dt.datetime.combine(end_date, dt.time.max, tzinfo=dt.timezone.utc)
    if (state.window_start is None) != (state.window_end is None):
        raise ValueError("stored historical sync window is incomplete")
    if state.window_start is not None:
        if state.window_start.date() != start_date or state.window_end.date() != end_date:
            raise ValueError("historical sync date window cannot change while resuming")
    else:
        # Pin the exact requested range on the first page, in the same transaction
        # as the cursor and fixture writes. A retry after rollback starts cleanly.
        state.window_start = requested_start
        state.window_end = requested_end
        db.flush()

    cursor = state.cursor or "page:1"
    reconcile_match = re.fullmatch(r"reconcile:([1-9][0-9]*)", cursor)
    if reconcile_match:
        if state.status != "partial":
            raise ValueError("reconciliation cursor requires a partial sync state")
        return {"status": "awaiting_reconciliation", "done": True, "inserted": 0, "updated": 0, "skipped": 0}
    page_match = re.fullmatch(r"page:([1-9][0-9]*)(?:;total:([1-9][0-9]*))?", cursor)
    if page_match is None:
        raise ValueError("malformed historical sync cursor")
    page = int(page_match.group(1))
    total_pages = int(page_match.group(2)) if page_match.group(2) is not None else None
    if total_pages is not None and total_pages < page:
        raise ValueError("invalid page cursor")

    state = begin_sync(db, scope)
    iterator = (api or ApiFootball()).iter_fixture_pages(
        league, start_date, end_date, season=season,
        start_page=page, expected_total_pages=total_pages,
    )
    try:
        current, reported_total, fixtures = next(iterator)
    except StopIteration:
        raise RuntimeError("API-Football returned no page for the requested cursor") from None
    if (
        not isinstance(current, int) or isinstance(current, bool)
        or not isinstance(reported_total, int) or isinstance(reported_total, bool)
        or reported_total < 1 or current != page or current > reported_total
    ):
        raise RuntimeError("API-Football page iterator returned invalid pagination metadata")
    if total_pages is not None and reported_total != total_pages:
        raise RuntimeError("API-Football page total changed while resuming")
    if not isinstance(fixtures, list):
        raise ValueError("provider page fixtures must be a list")

    fixture_ids = [fixture.get("fixture_id") for fixture in fixtures]
    if any(not isinstance(value, int) or isinstance(value, bool) or value <= 0 for value in fixture_ids):
        raise ValueError("provider page contains a missing or invalid fixture ID")
    if len(fixture_ids) != len(set(fixture_ids)):
        raise ValueError("provider page contains duplicate fixture IDs")
    known_ids = state.provider_record_ids or []
    if not isinstance(known_ids, list) or any(not isinstance(value, str) for value in known_ids):
        raise ValueError("stored provider fixture manifest is invalid")
    page_ids = [str(value) for value in fixture_ids]
    if set(known_ids).intersection(page_ids):
        raise ValueError("provider fixture ID was already processed in an earlier page")
    for fixture in fixtures:
        kickoff = fixture.get("date")
        if not isinstance(kickoff, dt.datetime) or kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise ValueError("provider page contains a fixture without a timezone-aware kickoff")
        kickoff_date = kickoff.astimezone(dt.timezone.utc).date()
        if kickoff_date < start_date or kickoff_date > end_date:
            raise ValueError("provider page contains a fixture outside the requested UTC date window")

    counts = {"inserted": 0, "updated": 0, "skipped": 0}
    for fixture in fixtures:
        counts[_upsert_fixture(db, league, fixture)] += 1

    is_last = current == reported_total
    next_cursor = f"reconcile:{reported_total}" if is_last else f"page:{current + 1};total:{reported_total}"
    state.provider_record_ids = [*known_ids, *page_ids]
    finish_sync(
        db, state, status="partial", fetched=len(fixtures),
        inserted=counts["inserted"], updated=counts["updated"], skipped=counts["skipped"],
        cursor=next_cursor, normalizer_version=NORMALIZER_VERSION,
    )
    return {
        "status": "awaiting_reconciliation" if is_last else "partial",
        "page": current, "total_pages": reported_total,
        "done": is_last, **counts, "fetched": len(fixtures),
    }


def restart_fixture_reconciliation(
    db: Session,
    *,
    league: str,
    start_date: dt.date,
    end_date: dt.date,
    season: int,
) -> dict:
    """Re-open a completed bounded window for a deliberate provider correction pass.

    This does not call the provider. The caller commits this reset, then invokes
    sync_next_fixture_page repeatedly and finally reconcile_fixture_backfill.
    Per-run counters are reset so reconciliation compares this pass with the
    local distinct fixture coverage rather than cumulative historical totals.
    """
    # Apply the same strict scope validation as the normal page worker before
    # constructing a ledger key or touching the database.
    if (
        not isinstance(start_date, dt.date) or isinstance(start_date, dt.datetime)
        or not isinstance(end_date, dt.date) or isinstance(end_date, dt.datetime)
    ):
        raise ValueError("fixture backfill bounds must be calendar dates")
    if not isinstance(season, int) or isinstance(season, bool) or season < 2000:
        raise ValueError("fixture backfill season must be a valid start year")
    if not isinstance(league, str) or not league.strip() or len(league) > 64:
        raise ValueError("fixture backfill league must be a non-empty identifier")
    if end_date < start_date:
        raise ValueError("end_date cannot precede start_date")
    scope = _scope(league, season, start_date, end_date)
    state = get_or_create_sync_state(db, scope)
    if (
        state.status != "complete"
        or re.fullmatch(r"complete:[1-9][0-9]*", state.cursor or "") is None
    ):
        raise ValueError("only a completed fixture window can be reopened")
    if state.window_start is None or state.window_end is None:
        raise ValueError("completed fixture window has no pinned dates")
    if state.window_start.date() != start_date or state.window_end.date() != end_date:
        raise ValueError("reconciliation date window differs from the completed window")

    state.status = "partial"
    state.cursor = "page:1"
    state.records_fetched = 0
    state.records_inserted = 0
    state.records_updated = 0
    state.records_skipped = 0
    state.records_rejected = 0
    state.provider_record_ids = []
    state.error = None
    state.updated_at = dt.datetime.now(dt.timezone.utc)
    return {"status": "reopened", "cursor": state.cursor, "provider_calls": 0}


def reconcile_fixture_backfill(
    db: Session,
    *,
    league: str,
    start_date: dt.date,
    end_date: dt.date,
    season: int,
) -> dict:
    """Mark a season complete only when stored distinct fixture IDs match all fetched rows."""
    # Reconciliation is a state-changing operation too: reject malformed scope
    # before deriving a ledger key or issuing any database query.
    if (
        not isinstance(start_date, dt.date) or isinstance(start_date, dt.datetime)
        or not isinstance(end_date, dt.date) or isinstance(end_date, dt.datetime)
    ):
        raise ValueError("fixture backfill bounds must be calendar dates")
    if not isinstance(season, int) or isinstance(season, bool) or season < 2000:
        raise ValueError("fixture backfill season must be a valid start year")
    if not isinstance(league, str) or not league.strip() or len(league) > 64:
        raise ValueError("fixture backfill league must be a non-empty identifier")
    if end_date < start_date:
        raise ValueError("end_date cannot precede start_date")
    scope = _scope(league, season, start_date, end_date)
    state = get_or_create_sync_state(db, scope)
    cursor_match = re.fullmatch(r"reconcile:([1-9][0-9]*)", state.cursor or "")
    if state.status != "partial" or cursor_match is None:
        raise ValueError("fixture pages have not all been processed")
    expected_pages = int(cursor_match.group(1))
    if (
        not isinstance(state.records_fetched, int)
        or isinstance(state.records_fetched, bool)
        or state.records_fetched < 0
    ):
        raise ValueError("historical sync fetched counter is invalid")
    if (
        not isinstance(state.provider_record_ids, list)
        or any(not isinstance(value, str) for value in state.provider_record_ids)
    ):
        raise ValueError("stored provider fixture manifest is invalid")
    if state.window_start is None or state.window_end is None:
        raise ValueError("historical sync window was not pinned")
    if state.window_start.date() != start_date or state.window_end.date() != end_date:
        raise ValueError("reconciliation date window differs from the original backfill window")
    window_start = dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc)
    window_end_exclusive = dt.datetime.combine(
        end_date + dt.timedelta(days=1), dt.time.min, tzinfo=dt.timezone.utc
    )
    stored_rows = db.execute(
        select(Match.ext_id, Match.fixture_id).where(
            Match.sport == "SOC", Match.league == league,
            Match.ext_id.like("af-%"),
            Match.fixture_id.is_not(None),
            Match.kickoff >= window_start,
            Match.kickoff < window_end_exclusive,
        )
    ).all()
    stored_ids = {str(fixture_id) for _, fixture_id in stored_rows}
    # Check both representations of provider identity: the canonical external
    # key and the numeric fixture_id column must encode the same API-Football ID.
    external_ids_valid = all(
        ext_id == f"af-{fixture_id}" for ext_id, fixture_id in stored_rows
    )
    stored = len(stored_ids)
    fetched = state.records_fetched
    expected_ids = state.provider_record_ids
    manifest_valid = (
        len(expected_ids) == fetched
        and len(set(expected_ids)) == fetched
    )
    if fetched <= 0 or stored <= 0 or stored != fetched or not manifest_valid or not external_ids_valid or stored_ids != set(expected_ids):
        state.status = "partial"
        state.error = (
            "empty provider history cannot be certified"
            if fetched <= 0 or stored <= 0
            else f"coverage mismatch: fetched={fetched}, stored_distinct={stored}, pages={expected_pages}"
        )
        state.updated_at = dt.datetime.now(dt.timezone.utc)
        return {"status": "partial", "complete": False, "fetched": fetched, "stored": stored}
    finish_sync(
        db, state, status="complete", cursor=f"complete:{expected_pages}",
        window_start=dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc),
        window_end=dt.datetime.combine(end_date, dt.time.max, tzinfo=dt.timezone.utc),
        normalizer_version=NORMALIZER_VERSION,
    )
    return {"status": "complete", "complete": True, "fetched": fetched, "stored": stored}
