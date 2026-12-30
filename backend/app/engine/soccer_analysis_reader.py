"""Read-only SOC evidence reader with an owned, consistent database snapshot.

This module is deliberately disconnected from API routes, schedulers, providers,
live predictions and stake logic. It reads only the stored shadow record and
its provenance rows, then delegates identity/sync interpretation to the pure
evidence builders.
"""
from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from typing import Any, Callable

from sqlalchemy import select, text

from ..models import (
    FixtureStatsSync,
    Match,
    ShadowPrediction,
    Team,
    TeamStat,
)
from .soccer_analysis_evidence import build_soccer_analysis_evidence


UTC = dt.timezone.utc
PROVIDER = "api_football"


def _utc(value: dt.datetime | str | None) -> dt.datetime | None:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, dt.datetime):
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _positive_ids(value: Any) -> list[int]:
    if not isinstance(value, list):
        return []
    if any(isinstance(item, bool) or not isinstance(item, int) or item <= 0 for item in value):
        return []
    return list(value)


def _valid_xg(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
        and value >= 0
    )


def _name_matches(actual: Any, expected: Any) -> bool:
    # Exact stored-name comparison only. No fuzzy or normalized identity matching.
    return isinstance(actual, str) and isinstance(expected, str) and actual == expected


def _team_stat_pair_valid(
    match: Match,
    home: Team,
    away: Team,
    rows: list[TeamStat],
    cutoff: dt.datetime,
) -> bool:
    if (
        match.sport != "SOC"
        or match.status != "final"
        or match.fixture_id is None
        or match.ext_id != f"af-{match.fixture_id}"
        or match.home_score is None
        or match.away_score is None
        or home.sport != "SOC"
        or away.sport != "SOC"
        or home.id == away.id
        or len(rows) != 2
    ):
        return False
    by_team = {row.team_id: row for row in rows}
    if len(by_team) != 2:
        return False
    home_row, away_row = by_team.get(home.id), by_team.get(away.id)
    if home_row is None or away_row is None:
        return False

    kickoff = _utc(match.kickoff)
    if kickoff is None:
        return False
    for row, team, opponent, venue, gf, ga in (
        (home_row, home, away, "H", match.home_score, match.away_score),
        (away_row, away, home, "A", match.away_score, match.home_score),
    ):
        row_date = _utc(row.date)
        updated = _utc(row.updated_at)
        if (
            row.team_id != team.id
            or row.fixture_id != match.fixture_id
            or row_date is None
            or abs((row_date - kickoff).total_seconds()) > 86400
            or updated is None
            or updated >= cutoff
            or row.venue != venue
            or not _name_matches(row.opponent, opponent.name)
            or row.gf != gf
            or row.ga != ga
            or row.source != PROVIDER
            or not _valid_xg(row.xg_for)
            or not _valid_xg(row.xg_against)
        ):
            return False
    return True


def _snapshot_observations_match(
    snapshot: dict,
    key: str,
    rows_by_fixture: dict[int, list[TeamStat]],
    matches_by_fixture: dict[int, list[Match]],
    team_id: int,
    expected_fixture_ids: list[int],
) -> bool:
    observations = snapshot.get(key)
    if not isinstance(observations, list):
        return False
    ids = []
    for item in observations:
        if not isinstance(item, dict):
            return False
        fixture_id = item.get("fixture_id")
        played_at = _utc(item.get("played_at"))
        if (
            isinstance(fixture_id, bool)
            or not isinstance(fixture_id, int)
            or fixture_id <= 0
            or played_at is None
            or not _valid_xg(item.get("xg_for"))
            or not _valid_xg(item.get("xg_against"))
        ):
            return False
        ids.append(fixture_id)
        candidates = matches_by_fixture.get(fixture_id, [])
        if len(candidates) != 1:
            return False
        match = candidates[0]
        rows = rows_by_fixture.get(fixture_id, [])
        row = next((r for r in rows if r.team_id == team_id), None)
        if row is None:
            return False
        kickoff = _utc(match.kickoff)
        row_date = _utc(row.date)
        if (
            kickoff is None
            or row_date is None
            or played_at != kickoff
            or row_date != kickoff
            or float(row.xg_for) != float(item["xg_for"])
            or float(row.xg_against) != float(item["xg_against"])
        ):
            return False
    return len(ids) == len(set(ids)) and set(ids) == set(expected_fixture_ids)


def _domain_pair_status(
    fixture_ids: list[int],
    matches_by_fixture: dict[int, list[Match]],
    rows_by_fixture: dict[int, list[TeamStat]],
    teams_by_id: dict[int, Team],
    cutoff: dt.datetime,
) -> dict[int, bool]:
    result = {}
    for fixture_id in fixture_ids:
        candidates = matches_by_fixture.get(fixture_id, [])
        if len(candidates) != 1:
            result[fixture_id] = False
            continue
        match = candidates[0]
        home, away = teams_by_id.get(match.home_id), teams_by_id.get(match.away_id)
        result[fixture_id] = bool(
            home is not None
            and away is not None
            and _team_stat_pair_valid(
                match, home, away, rows_by_fixture.get(fixture_id, []), cutoff
            )
        )
    return result



def _numeric_matches(actual: Any, expected: float) -> bool:
    return (
        not isinstance(actual, bool)
        and isinstance(actual, (int, float))
        and math.isfinite(float(actual))
        and math.isclose(float(actual), expected, rel_tol=1e-9, abs_tol=1e-9)
    )


def _league_baseline_snapshot_matches(
    feature_snapshot: dict,
    fixture_ids: list[int],
    matches_by_fixture: dict[int, list[Match]],
    rows_by_fixture: dict[int, list[TeamStat]],
) -> bool:
    """Reproduce the league aggregates from the exact frozen fixture ID set."""
    count = feature_snapshot.get("league_fixtures")
    if (
        isinstance(count, bool)
        or not isinstance(count, int)
        or count != len(fixture_ids)
        or not fixture_ids
    ):
        return False

    home_values: list[float] = []
    away_values: list[float] = []
    for fixture_id in fixture_ids:
        candidates = matches_by_fixture.get(fixture_id, [])
        if len(candidates) != 1:
            return False
        match = candidates[0]
        by_team = {row.team_id: row for row in rows_by_fixture.get(fixture_id, [])}
        home_row = by_team.get(match.home_id)
        away_row = by_team.get(match.away_id)
        if home_row is None or away_row is None:
            return False
        if not _valid_xg(home_row.xg_for) or not _valid_xg(away_row.xg_for):
            return False
        home_values.append(float(home_row.xg_for))
        away_values.append(float(away_row.xg_for))

    home_mean = sum(home_values) / len(home_values)
    away_mean = sum(away_values) / len(away_values)
    league_mean = (home_mean + away_mean) / 2.0
    if not all(math.isfinite(value) and value > 0 for value in (home_mean, away_mean, league_mean)):
        return False
    weight = len(fixture_ids) / (len(fixture_ids) + 30.0)
    home_multiplier = math.exp(weight * math.log(home_mean / away_mean))

    if not _numeric_matches(feature_snapshot.get("league_xg"), league_mean):
        return False
    if "league_home_xg" in feature_snapshot and not _numeric_matches(
        feature_snapshot.get("league_home_xg"), home_mean
    ):
        return False
    if "league_away_xg" in feature_snapshot and not _numeric_matches(
        feature_snapshot.get("league_away_xg"), away_mean
    ):
        return False

    multipliers = [
        feature_snapshot[key]
        for key in ("league_home_multiplier", "home_multiplier")
        if key in feature_snapshot
    ]
    return bool(multipliers) and all(
        _numeric_matches(value, home_multiplier) for value in multipliers
    )

def read_soccer_analysis_evidence(
    session_factory: Callable,
    shadow_prediction_id: int,
    *,
    generated_at: dt.datetime,
    min_team_matches: int = 5,
    min_league_fixtures: int = 30,
) -> dict[str, Any]:
    """Read one SOC shadow's evidence inside an owned consistent read snapshot.

    PostgreSQL uses REPEATABLE READ READ ONLY, set before the first SELECT.
    SQLite explicitly starts a read transaction. Other dialects fail closed.
    The factory must create a new, dedicated SQLAlchemy Session.
    """
    if (
        isinstance(shadow_prediction_id, bool)
        or not isinstance(shadow_prediction_id, int)
        or shadow_prediction_id <= 0
    ):
        raise ValueError("shadow_prediction_id must be a positive integer")
    generated = _utc(generated_at)
    if generated is None:
        raise ValueError("generated_at must be a valid timestamp")

    session = session_factory()
    try:
        bind = session.get_bind()
        dialect = bind.dialect.name
        with session.begin():
            if dialect == "postgresql":
                session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            elif dialect == "sqlite":
                # sqlite3's legacy transaction mode does not begin on SELECT.
                # Explicit BEGIN pins all subsequent reads to one snapshot.
                session.connection().exec_driver_sql("BEGIN")
            else:
                raise RuntimeError("SOC evidence snapshot is unsupported for this database dialect")

            shadow = session.scalar(
                select(ShadowPrediction).where(ShadowPrediction.id == shadow_prediction_id)
            )
            if shadow is None:
                raise ValueError("shadow prediction does not exist")
            if shadow.sport != "SOC" or shadow.market != "1x2":
                raise ValueError("reader accepts only SOC 1x2 shadow predictions")

            match = session.get(Match, shadow.match_id)
            if match is None:
                raise ValueError("shadow prediction has no canonical Match row")
            home = session.get(Team, match.home_id)
            away = session.get(Team, match.away_id)
            if home is None or away is None:
                raise ValueError("canonical match team rows are missing")

            source = shadow.source_snapshot if isinstance(shadow.source_snapshot, dict) else {}
            feature = shadow.feature_snapshot if isinstance(shadow.feature_snapshot, dict) else {}
            raw_home_ids = source.get("home_team_fixture_ids")
            raw_away_ids = source.get("away_team_fixture_ids")
            raw_league_ids = feature.get("league_fixture_ids")
            if not all(isinstance(value, list) for value in (raw_home_ids, raw_away_ids, raw_league_ids)):
                raise ValueError("shadow snapshot fixture ID domains must be lists")
            home_ids = _positive_ids(raw_home_ids)
            away_ids = _positive_ids(raw_away_ids)
            league_ids = _positive_ids(raw_league_ids)
            all_ids = sorted(set(home_ids + away_ids + league_ids + ([match.fixture_id] if isinstance(match.fixture_id, int) and not isinstance(match.fixture_id, bool) and match.fixture_id > 0 else [])))
            if not all_ids or len(home_ids) != len(raw_home_ids) or len(away_ids) != len(raw_away_ids) or len(league_ids) != len(raw_league_ids):
                raise ValueError("shadow snapshot contains missing or invalid fixture IDs")

            matches = list(session.scalars(
                select(Match).where(Match.fixture_id.in_(all_ids))
            ))
            matches_by_fixture: dict[int, list[Match]] = defaultdict(list)
            for item in matches:
                matches_by_fixture[item.fixture_id].append(item)
            canonical_ids = {
                fixture_id: candidates[0].id
                for fixture_id, candidates in matches_by_fixture.items()
                if len(candidates) == 1
            }

            sync_states = list(session.scalars(
                select(FixtureStatsSync).where(
                    FixtureStatsSync.provider == PROVIDER,
                    FixtureStatsSync.fixture_id.in_(all_ids),
                )
            ))
            stat_rows = list(session.scalars(
                select(TeamStat).where(TeamStat.fixture_id.in_(all_ids))
            ))
            rows_by_fixture: dict[int, list[TeamStat]] = defaultdict(list)
            for row in stat_rows:
                rows_by_fixture[row.fixture_id].append(row)

            team_ids = {home.id, away.id}
            for fixture_matches in matches_by_fixture.values():
                for fixture_match in fixture_matches:
                    team_ids.update((fixture_match.home_id, fixture_match.away_id))
            teams = list(session.scalars(select(Team).where(Team.id.in_(sorted(team_ids)))))
            teams_by_id = {team.id: team for team in teams}

            fixture_match_ids = [
                item.id for item in matches_by_fixture.get(match.fixture_id, [])
            ]
            evidence = build_soccer_analysis_evidence(
                {
                    "feature_cutoff": shadow.feature_cutoff,
                    "predicted_at": shadow.predicted_at,
                    "feature_snapshot": feature,
                    "source_snapshot": source,
                },
                match=match,
                home_team=home,
                away_team=away,
                fixture_match_ids=fixture_match_ids,
                sync_states=sync_states,
                canonical_match_ids=canonical_ids,
                min_team_matches=min_team_matches,
                min_league_fixtures=min_league_fixtures,
            )

            cutoff = _utc(shadow.feature_cutoff)
            if cutoff is None:
                raise ValueError("shadow feature_cutoff is invalid")
            pair_ok = _domain_pair_status(
                all_ids, matches_by_fixture, rows_by_fixture, teams_by_id, cutoff
            )
            domains = evidence["coverage"]["domains"]
            for domain in domains:
                ids = domain["fixture_ids"]
                if domain["status"] == "complete" and not all(pair_ok.get(fid, False) for fid in ids):
                    domain["status"] = "unknown"
                    domain["reason"] = "team_stat_pair_missing_invalid_or_post_cutoff"
            # Frozen team observations must still match the exact persisted rows
            # admitted by the model. This is stricter than sync-state validation.
            if domains[0]["status"] == "complete" and not _snapshot_observations_match(
                source, "home_team_observations", rows_by_fixture, matches_by_fixture,
                home.id, domains[0]["fixture_ids"]
            ):
                domains[0]["status"] = "unknown"
                domains[0]["reason"] = "home_team_snapshot_mismatch"
            if domains[1]["status"] == "complete" and not _snapshot_observations_match(
                source, "away_team_observations", rows_by_fixture, matches_by_fixture,
                away.id, domains[1]["fixture_ids"]
            ):
                domains[1]["status"] = "unknown"
                domains[1]["reason"] = "away_team_snapshot_mismatch"
            if domains[2]["status"] == "complete" and not _league_baseline_snapshot_matches(
                feature, domains[2]["fixture_ids"], matches_by_fixture, rows_by_fixture
            ):
                domains[2]["status"] = "unknown"
                domains[2]["reason"] = "league_baseline_snapshot_mismatch"
            statuses = [domain["status"] for domain in domains]
            evidence["coverage"]["overall_status"] = (
                "failed" if "failed" in statuses
                else "complete" if statuses and all(s == "complete" for s in statuses)
                else "partial" if "partial" in statuses
                else "unknown"
            )
            evidence["shadow"] = {
                "id": shadow.id,
                "match_id": shadow.match_id,
                "engine_version": shadow.engine_version,
                "feature_cutoff": shadow.feature_cutoff,
                "predicted_at": shadow.predicted_at,
                "generated_at": generated,
            }
            return evidence
    finally:
        session.close()
