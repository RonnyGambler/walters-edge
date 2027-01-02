"""Diagnostic-only comparison of provider-scoped and canonical NBA efficiency.

This module deliberately does not call the prediction model, score outcomes,
change production readers, or emit betting recommendations. Both paths are
evaluated at the same historical cutoff so differences and coverage gaps can
be reviewed before any future integration.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from .nba_efficiency_data import (
    load_canonical_nba_league_efficiency,
    load_canonical_nba_team_efficiency,
    load_nba_league_efficiency,
    load_nba_team_efficiency,
)

UTC = dt.timezone.utc


def _aware_cutoff(value: dt.datetime) -> dt.datetime:
    if (not isinstance(value, dt.datetime) or value.tzinfo is None
            or value.utcoffset() is None):
        raise ValueError("cutoff must be timezone-aware")
    return value.astimezone(UTC)


def _positive_int(value, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True)
class NBAEfficiencyTeamShadow:
    provider_team_id: str
    canonical_team_id: int
    provider_games: int | None
    canonical_games: int | None
    provider_offensive_rating: float | None
    canonical_offensive_rating: float | None
    offensive_rating_delta: float | None
    provider_defensive_rating: float | None
    canonical_defensive_rating: float | None
    defensive_rating_delta: float | None
    provider_pace: float | None
    canonical_pace: float | None
    pace_delta: float | None
    comparable: bool
    same_game_population: bool
    provider_only_games: tuple[str, ...]
    canonical_only_games: tuple[str, ...]


@dataclass(frozen=True)
class NBAEfficiencyShadowReport:
    provider: str
    cutoff: dt.datetime
    requested_teams: int
    comparable_teams: int
    provider_missing_teams: int
    canonical_missing_teams: int
    teams: tuple[NBAEfficiencyTeamShadow, ...]
    provider_league_games: int | None
    canonical_league_games: int | None
    provider_league_offensive_rating: float | None
    canonical_league_offensive_rating: float | None
    league_offensive_rating_delta: float | None
    provider_league_pace: float | None
    canonical_league_pace: float | None
    league_pace_delta: float | None
    league_same_game_population: bool
    provider_only_league_games: tuple[str, ...]
    canonical_only_league_games: tuple[str, ...]
    mean_absolute_offensive_delta: float | None
    mean_absolute_defensive_delta: float | None
    mean_absolute_pace_delta: float | None
    diagnostic_only: bool = True
    engine_version: str = "nba-efficiency-shadow-v1"


def compare_nba_efficiency_sources(
    db,
    *,
    provider: str,
    team_identity_pairs: tuple[tuple[str, int], ...],
    cutoff: dt.datetime,
    providers: tuple[str, ...] | None = None,
    lookback_days: int = 420,
    team_limit: int = 20,
    league_limit: int = 500,
    min_team_games: int = 5,
    min_league_games: int = 30,
) -> NBAEfficiencyShadowReport:
    """Compare both efficiency data paths at one as-of/known-at cutoff.

    team_identity_pairs contains explicit, already-reviewed pairs of
    (provider_team_id, canonical_team_id). No name matching or identity
    resolution is attempted here. Missing samples are reported, not imputed.
    """
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    target = _aware_cutoff(cutoff)
    _positive_int(lookback_days, "lookback_days")
    _positive_int(team_limit, "team_limit")
    _positive_int(league_limit, "league_limit")
    _positive_int(min_team_games, "min_team_games")
    _positive_int(min_league_games, "min_league_games")
    if not isinstance(team_identity_pairs, tuple) or not team_identity_pairs:
        raise ValueError("team_identity_pairs must be a non-empty tuple")
    if providers is None:
        provider_scope = (provider,)
    elif (not isinstance(providers, tuple) or not providers
          or any(not isinstance(item, str) or not item.strip() for item in providers)):
        raise ValueError("providers must be a non-empty tuple of provider names")
    else:
        provider_scope = providers
    if provider_scope != (provider,):
        raise ValueError(
            "shadow comparison requires exactly the same single provider on both paths"
        )

    provider_ids = []
    canonical_ids = []
    for item in team_identity_pairs:
        if not isinstance(item, tuple) or len(item) != 2:
            raise ValueError("each team identity pair must contain two values")
        provider_team_id, canonical_team_id = item
        if not isinstance(provider_team_id, str) or not provider_team_id.strip():
            raise ValueError("provider team IDs must be non-empty strings")
        if (isinstance(canonical_team_id, bool)
                or not isinstance(canonical_team_id, int) or canonical_team_id < 1):
            raise ValueError("canonical team IDs must be positive integers")
        provider_ids.append(provider_team_id)
        canonical_ids.append(canonical_team_id)
    if len(set(provider_ids)) != len(provider_ids):
        raise ValueError("provider team IDs must be unique")
    if len(set(canonical_ids)) != len(canonical_ids):
        raise ValueError("canonical team IDs must be unique")

    from .nba_canonical_observation_projection import load_canonical_nba_observation_pairs

    # Compare only identical provider-game populations, not merely equal counts.
    projected_pairs = load_canonical_nba_observation_pairs(
        db, provider=provider, as_of=target, known_at=target,
        lookback_days=lookback_days, limit=500,
    )
    provider_games_by_match: dict[int, set[str]] = {}
    for pair in projected_pairs:
        provider_games_by_match.setdefault(pair.canonical_match_id, set()).add(
            pair.provider_game_id
        )
    # A canonical match claimed by multiple opaque game IDs from the same
    # provider is ambiguous for population comparison; do not choose a winner.
    match_to_provider_game = {
        match_id: next(iter(game_ids))
        for match_id, game_ids in provider_games_by_match.items()
        if len(game_ids) == 1
    }

    comparisons = []
    off_deltas = []
    def_deltas = []
    pace_deltas = []
    provider_missing = 0
    canonical_missing = 0
    for provider_team_id, canonical_team_id in team_identity_pairs:
        provider_data = load_nba_team_efficiency(
            db, provider, provider_team_id, target,
            lookback_days=lookback_days, limit=team_limit,
            min_games=min_team_games,
        )
        canonical_data = load_canonical_nba_team_efficiency(
            db, canonical_team_id, target, providers=provider_scope,
            lookback_days=lookback_days, limit=team_limit,
            min_games=min_team_games,
        )
        if provider_data is None:
            provider_missing += 1
        if canonical_data is None:
            canonical_missing += 1
        provider_games = set(provider_data.game_ids) if provider_data else set()
        canonical_games = (
            {match_to_provider_game[match_id] for match_id in canonical_data.match_ids
             if match_id in match_to_provider_game}
            if canonical_data else set()
        )
        same_population = (
            provider_data is not None and canonical_data is not None
            and len(canonical_games) == len(canonical_data.match_ids)
            and provider_games == canonical_games
        )
        provider_only = tuple(sorted(provider_games - canonical_games))
        canonical_only = tuple(sorted(canonical_games - provider_games))
        comparable = same_population
        if comparable:
            off_delta = canonical_data.offensive_rating - provider_data.offensive_rating
            def_delta = canonical_data.defensive_rating - provider_data.defensive_rating
            pace_delta = canonical_data.pace - provider_data.pace
            if not all(math.isfinite(value) for value in (off_delta, def_delta, pace_delta)):
                comparable = False
                off_delta = def_delta = pace_delta = None
            else:
                off_deltas.append(off_delta)
                def_deltas.append(def_delta)
                pace_deltas.append(pace_delta)
        else:
            off_delta = def_delta = pace_delta = None
        comparisons.append(NBAEfficiencyTeamShadow(
            provider_team_id=provider_team_id,
            canonical_team_id=canonical_team_id,
            provider_games=provider_data.games if provider_data else None,
            canonical_games=canonical_data.games if canonical_data else None,
            provider_offensive_rating=provider_data.offensive_rating if provider_data else None,
            canonical_offensive_rating=canonical_data.offensive_rating if canonical_data else None,
            offensive_rating_delta=off_delta,
            provider_defensive_rating=provider_data.defensive_rating if provider_data else None,
            canonical_defensive_rating=canonical_data.defensive_rating if canonical_data else None,
            defensive_rating_delta=def_delta,
            provider_pace=provider_data.pace if provider_data else None,
            canonical_pace=canonical_data.pace if canonical_data else None,
            pace_delta=pace_delta,
            comparable=comparable,
            same_game_population=same_population,
            provider_only_games=provider_only,
            canonical_only_games=canonical_only,
        ))

    provider_league = load_nba_league_efficiency(
        db, provider, target, lookback_days=lookback_days,
        limit=league_limit, min_games=min_league_games,
    )
    canonical_league = load_canonical_nba_league_efficiency(
        db, target, providers=provider_scope, lookback_days=lookback_days,
        limit=league_limit, min_games=min_league_games,
    )
    provider_league_games = set(provider_league.game_ids) if provider_league else set()
    canonical_league_games = (
        {match_to_provider_game[match_id] for match_id in canonical_league.match_ids
         if match_id in match_to_provider_game}
        if canonical_league else set()
    )
    league_same_population = (
        provider_league is not None and canonical_league is not None
        and len(canonical_league_games) == len(canonical_league.match_ids)
        and provider_league_games == canonical_league_games
    )
    provider_only_league = tuple(sorted(provider_league_games - canonical_league_games))
    canonical_only_league = tuple(sorted(canonical_league_games - provider_league_games))
    league_comparable = league_same_population
    league_off_delta = (
        canonical_league.offensive_rating - provider_league.offensive_rating
        if league_comparable else None
    )
    league_pace_delta = (
        canonical_league.pace - provider_league.pace
        if league_comparable else None
    )
    return NBAEfficiencyShadowReport(
        provider=provider,
        cutoff=target,
        requested_teams=len(comparisons),
        comparable_teams=sum(item.comparable for item in comparisons),
        provider_missing_teams=provider_missing,
        canonical_missing_teams=canonical_missing,
        teams=tuple(comparisons),
        provider_league_games=provider_league.games if provider_league else None,
        canonical_league_games=canonical_league.games if canonical_league else None,
        provider_league_offensive_rating=(
            provider_league.offensive_rating if provider_league else None
        ),
        canonical_league_offensive_rating=(
            canonical_league.offensive_rating if canonical_league else None
        ),
        league_offensive_rating_delta=league_off_delta,
        provider_league_pace=provider_league.pace if provider_league else None,
        canonical_league_pace=canonical_league.pace if canonical_league else None,
        league_pace_delta=league_pace_delta,
        league_same_game_population=league_same_population,
        provider_only_league_games=provider_only_league,
        canonical_only_league_games=canonical_only_league,
        mean_absolute_offensive_delta=(
            sum(abs(value) for value in off_deltas) / len(off_deltas)
            if off_deltas else None
        ),
        mean_absolute_defensive_delta=(
            sum(abs(value) for value in def_deltas) / len(def_deltas)
            if def_deltas else None
        ),
        mean_absolute_pace_delta=(
            sum(abs(value) for value in pace_deltas) / len(pace_deltas)
            if pace_deltas else None
        ),
    )



@dataclass(frozen=True)
class NBAEfficiencyShadowWindowReport:
    """Aggregated diagnostic results across multiple historical cutoffs."""
    provider: str
    start: dt.datetime
    end: dt.datetime
    requested_cutoffs: int
    completed_cutoffs: int
    requested_team_observations: int
    comparable_team_observations: int
    team_coverage: float
    mean_absolute_offensive_delta: float | None
    mean_absolute_defensive_delta: float | None
    mean_absolute_pace_delta: float | None
    comparable_league_cutoffs: int
    mean_absolute_league_offensive_delta: float | None
    mean_absolute_league_pace_delta: float | None
    cutoff_reports: tuple[NBAEfficiencyShadowReport, ...]
    diagnostic_only: bool = True
    engine_version: str = "nba-efficiency-shadow-window-v1"


def evaluate_nba_efficiency_shadow_windows(
    db,
    *,
    provider: str,
    team_identity_pairs: tuple[tuple[str, int], ...],
    cutoffs: tuple[dt.datetime, ...],
    providers: tuple[str, ...] | None = None,
    lookback_days: int = 420,
    team_limit: int = 20,
    league_limit: int = 500,
    min_team_games: int = 5,
    min_league_games: int = 30,
) -> NBAEfficiencyShadowWindowReport:
    """Run the diagnostic comparison at multiple historical information cutoffs.

    Cutoffs are normalized to UTC, sorted, and required to be unique. Each
    cutoff is evaluated independently; no future observation or claim is
    carried backward into an earlier report.
    """
    if not isinstance(cutoffs, tuple) or not cutoffs:
        raise ValueError("cutoffs must be a non-empty tuple")
    normalized = tuple(sorted(_aware_cutoff(value) for value in cutoffs))
    if len(set(normalized)) != len(normalized):
        raise ValueError("cutoffs must be unique")
    reports = tuple(
        compare_nba_efficiency_sources(
            db,
            provider=provider,
            team_identity_pairs=team_identity_pairs,
            cutoff=cutoff,
            providers=providers,
            lookback_days=lookback_days,
            team_limit=team_limit,
            league_limit=league_limit,
            min_team_games=min_team_games,
            min_league_games=min_league_games,
        )
        for cutoff in normalized
    )
    comparable = [
        item for report in reports for item in report.teams if item.comparable
    ]
    off = [abs(item.offensive_rating_delta) for item in comparable]
    defense = [abs(item.defensive_rating_delta) for item in comparable]
    pace = [abs(item.pace_delta) for item in comparable]
    league = [
        report for report in reports
        if report.league_offensive_rating_delta is not None
        and report.league_pace_delta is not None
    ]
    requested = sum(report.requested_teams for report in reports)
    return NBAEfficiencyShadowWindowReport(
        provider=provider,
        start=normalized[0],
        end=normalized[-1],
        requested_cutoffs=len(normalized),
        completed_cutoffs=len(reports),
        requested_team_observations=requested,
        comparable_team_observations=len(comparable),
        team_coverage=(len(comparable) / requested if requested else 0.0),
        verified_team_mapping_coverage=(
            verified_mappings / requested if requested else 0.0
        ),
        mean_absolute_offensive_delta=sum(off) / len(off) if off else None,
        mean_absolute_defensive_delta=sum(defense) / len(defense) if defense else None,
        mean_absolute_pace_delta=sum(pace) / len(pace) if pace else None,
        comparable_league_cutoffs=len(league),
        mean_absolute_league_offensive_delta=(
            sum(abs(report.league_offensive_rating_delta) for report in league) / len(league)
            if league else None
        ),
        mean_absolute_league_pace_delta=(
            sum(abs(report.league_pace_delta) for report in league) / len(league)
            if league else None
        ),
        cutoff_reports=reports,
    )



@dataclass(frozen=True)
class NBAEfficiencyShadowClaimCutoffReport:
    """One cutoff with identity coverage resolved bitemporally from persisted claims."""
    cutoff: dt.datetime
    observed_provider_team_ids: int
    verified_team_mappings: int
    unresolved_team_ids: tuple[str, ...]
    conflicting_team_ids: tuple[str, ...]
    revoked_team_ids: tuple[str, ...]
    duplicate_canonical_team_ids: tuple[int, ...]
    report: NBAEfficiencyShadowReport | None


@dataclass(frozen=True)
class NBAEfficiencyShadowClaimWindowReport:
    provider: str
    start: dt.datetime
    end: dt.datetime
    requested_cutoffs: int
    cutoff_reports: tuple[NBAEfficiencyShadowClaimCutoffReport, ...]
    requested_team_observations: int
    comparable_team_observations: int
    team_coverage: float
    verified_team_mapping_coverage: float
    mean_absolute_offensive_delta: float | None
    mean_absolute_defensive_delta: float | None
    mean_absolute_pace_delta: float | None
    diagnostic_only: bool = True
    engine_version: str = "nba-efficiency-shadow-claims-v1"


def evaluate_nba_efficiency_shadow_from_claims(
    db,
    *,
    provider: str,
    cutoffs: tuple[dt.datetime, ...],
    lookback_days: int = 420,
    team_limit: int = 20,
    league_limit: int = 500,
    min_team_games: int = 5,
    min_league_games: int = 30,
) -> NBAEfficiencyShadowClaimWindowReport:
    """Evaluate historical cutoffs using only team claims knowable at each cutoff.

    Provider team IDs are discovered from persisted observations. For every
    cutoff, the complete bitemporal claim history is resolved independently.
    Unresolved, conflicting, revoked, and duplicate canonical mappings are
    excluded rather than guessed or carried from another cutoff.
    """
    from sqlalchemy import select
    from app.engine.provider_identity_claim_store import resolve_provider_identity_claim
    from app.models import NBATeamGameObservation

    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    if not isinstance(cutoffs, tuple) or not cutoffs:
        raise ValueError("cutoffs must be a non-empty tuple")
    _positive_int(lookback_days, "lookback_days")
    _positive_int(team_limit, "team_limit")
    _positive_int(league_limit, "league_limit")
    _positive_int(min_team_games, "min_team_games")
    _positive_int(min_league_games, "min_league_games")
    normalized = tuple(sorted(_aware_cutoff(value) for value in cutoffs))
    if len(set(normalized)) != len(normalized):
        raise ValueError("cutoffs must be unique")

    cutoff_reports = []
    for cutoff in normalized:
        since = cutoff - dt.timedelta(days=lookback_days)
        provider_team_ids = tuple(sorted(
            value for value in db.scalars(
                select(NBATeamGameObservation.provider_team_id)
                .where(
                    NBATeamGameObservation.provider == provider,
                    NBATeamGameObservation.game_date >= since,
                    NBATeamGameObservation.game_date < cutoff,
                    NBATeamGameObservation.observed_at < cutoff,
                )
                .distinct()
            ).all()
            if isinstance(value, str) and value.strip()
        ))
        verified: list[tuple[str, int]] = []
        unresolved: list[str] = []
        conflicting: list[str] = []
        revoked: list[str] = []
        for provider_team_id in provider_team_ids:
            resolution = resolve_provider_identity_claim(
                db,
                sport="NBA",
                entity_type="team",
                provider=provider,
                external_id=provider_team_id,
                identity_valid_at=cutoff,
                known_at=cutoff,
            )
            if resolution.status == "verified" and isinstance(resolution.canonical_id, int) and not isinstance(resolution.canonical_id, bool) and resolution.canonical_id > 0:
                verified.append((provider_team_id, resolution.canonical_id))
            elif resolution.status == "conflict":
                conflicting.append(provider_team_id)
            elif resolution.status == "revoked":
                revoked.append(provider_team_id)
            else:
                unresolved.append(provider_team_id)

        canonical_to_provider: dict[int, list[str]] = {}
        for provider_team_id, canonical_team_id in verified:
            canonical_to_provider.setdefault(canonical_team_id, []).append(provider_team_id)
        duplicate_canonical_ids = tuple(sorted(
            canonical_id for canonical_id, ids in canonical_to_provider.items()
            if len(ids) > 1
        ))
        duplicate_provider_ids = {
            provider_team_id
            for canonical_id in duplicate_canonical_ids
            for provider_team_id in canonical_to_provider[canonical_id]
        }
        verified = [
            pair for pair in verified if pair[0] not in duplicate_provider_ids
        ]
        report = (
            compare_nba_efficiency_sources(
                db,
                provider=provider,
                team_identity_pairs=tuple(verified),
                cutoff=cutoff,
                providers=(provider,),
                lookback_days=lookback_days,
                team_limit=team_limit,
                league_limit=league_limit,
                min_team_games=min_team_games,
                min_league_games=min_league_games,
            )
            if verified else None
        )
        cutoff_reports.append(NBAEfficiencyShadowClaimCutoffReport(
            cutoff=cutoff,
            observed_provider_team_ids=len(provider_team_ids),
            verified_team_mappings=len(verified),
            unresolved_team_ids=tuple(unresolved),
            conflicting_team_ids=tuple(conflicting),
            revoked_team_ids=tuple(revoked),
            duplicate_canonical_team_ids=duplicate_canonical_ids,
            report=report,
        ))

    reports = [item.report for item in cutoff_reports if item.report is not None]
    comparable = [
        team for report in reports for team in report.teams if team.comparable
    ]
    # Coverage denominator includes every observed provider team ID, including
    # unresolved/conflicting/revoked identities and duplicate canonical claims.
    # Otherwise identity gaps disappear from the denominator and coverage is overstated.
    requested = sum(item.observed_provider_team_ids for item in cutoff_reports)
    verified_mappings = sum(item.verified_team_mappings for item in cutoff_reports)
    off = [abs(team.offensive_rating_delta) for team in comparable]
    defense = [abs(team.defensive_rating_delta) for team in comparable]
    pace = [abs(team.pace_delta) for team in comparable]
    return NBAEfficiencyShadowClaimWindowReport(
        provider=provider,
        start=normalized[0],
        end=normalized[-1],
        requested_cutoffs=len(normalized),
        cutoff_reports=tuple(cutoff_reports),
        requested_team_observations=requested,
        comparable_team_observations=len(comparable),
        team_coverage=(len(comparable) / requested if requested else 0.0),
        mean_absolute_offensive_delta=sum(off) / len(off) if off else None,
        mean_absolute_defensive_delta=sum(defense) / len(defense) if defense else None,
        mean_absolute_pace_delta=sum(pace) / len(pace) if pace else None,
    )
