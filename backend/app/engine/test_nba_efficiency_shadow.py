import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.nba_efficiency_shadow import (
    compare_nba_efficiency_sources,
    evaluate_nba_efficiency_shadow_windows,
    evaluate_nba_efficiency_shadow_from_claims,
)
from app.models import Match, NBATeamGameObservation, ProviderIdentityClaimEvent, Team

UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 29, 12, tzinfo=UTC)


def _seed(session, games=6, team_a_status="verified", team_b_status="verified", unresolved_game_index=None):
    session.add_all([
        Team(id=1, sport="NBA", name="Canonical A", short="CA", roof=""),
        Team(id=2, sport="NBA", name="Canonical B", short="CB", roof=""),
    ])
    session.flush()
    session.add_all([
        ProviderIdentityClaimEvent(
            event_id="team-a", sport="NBA", entity_type="team", provider="feed-a",
            external_id="opaque-a", status=team_a_status,
            valid_from=dt.datetime(2026, 11, 1, tzinfo=UTC), valid_to=None,
            recorded_at=dt.datetime(2026, 11, 1, tzinfo=UTC),
            canonical_team_id=1 if team_a_status == "verified" else None, canonical_match_id=None,
            evidence_ref="sha256:" + "a" * 64, source="test",
        ),
        ProviderIdentityClaimEvent(
            event_id="team-b", sport="NBA", entity_type="team", provider="feed-a",
            external_id="opaque-b", status=team_b_status,
            valid_from=dt.datetime(2026, 11, 1, tzinfo=UTC), valid_to=None,
            recorded_at=dt.datetime(2026, 11, 1, tzinfo=UTC),
            canonical_team_id=2 if team_b_status == "verified" else None, canonical_match_id=None,
            evidence_ref="sha256:" + "b" * 64, source="test",
        ),
    ])
    for index in range(games):
        game_date = dt.datetime(2026, 12, 20 - index, 20, tzinfo=UTC)
        observed_at = game_date + dt.timedelta(hours=2)
        game_id = f"opaque-game-{index}"
        match_id = 100 + index
        session.add(Match(
            id=match_id, sport="NBA", league="NBA", ext_id=f"canonical-{match_id}",
            home_id=1, away_id=2, kickoff=game_date, status="final",
        ))
        session.add(ProviderIdentityClaimEvent(
            event_id=f"game-{index}", sport="NBA", entity_type="game",
            provider="feed-a", external_id=game_id,
            status=("unresolved" if index == unresolved_game_index else "verified"),
            valid_from=game_date - dt.timedelta(days=1), valid_to=None,
            recorded_at=game_date - dt.timedelta(hours=1),
            canonical_team_id=None,
            canonical_match_id=None if index == unresolved_game_index else match_id,
            evidence_ref="sha256:" + "c" * 64, source="test",
        ))
        for team, opponent, points in (
            ("opaque-a", "opaque-b", 110 + index),
            ("opaque-b", "opaque-a", 100 + index),
        ):
            session.add(NBATeamGameObservation(
                provider="feed-a", provider_game_id=game_id,
                provider_team_id=team, opponent_provider_team_id=opponent,
                game_date=game_date, observed_at=observed_at, status="final",
                points=points, field_goals_attempted=85,
                free_throws_attempted=20, offensive_rebounds=10,
                turnovers=12, normalizer_version="norm-v1",
            ))
    session.flush()


def _run(session):
    return compare_nba_efficiency_sources(
        session,
        provider="feed-a",
        providers=("feed-a",),
        team_identity_pairs=(("opaque-a", 1), ("opaque-b", 2)),
        cutoff=CUTOFF,
        min_team_games=5,
        min_league_games=5,
    )


def test_shadow_comparison_reports_zero_deltas_for_equivalent_sources():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session)
            report = _run(session)
        assert report.diagnostic_only is True
        assert report.requested_teams == 2
        assert report.comparable_teams == 2
        assert report.provider_missing_teams == 0
        assert report.canonical_missing_teams == 0
        assert all(item.comparable and item.same_game_population for item in report.teams)
        assert report.mean_absolute_offensive_delta == pytest.approx(0)
        assert report.mean_absolute_defensive_delta == pytest.approx(0)
        assert report.mean_absolute_pace_delta == pytest.approx(0)
        assert report.league_offensive_rating_delta == pytest.approx(0)
        assert report.league_pace_delta == pytest.approx(0)
        assert report.league_same_game_population is True
    finally:
        engine.dispose()


def test_shadow_comparison_reports_identity_coverage_gap_without_imputation():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session, team_a_status="unresolved")
            report = _run(session)
        assert report.provider_missing_teams == 0
        assert report.canonical_missing_teams == 2
        assert report.comparable_teams == 0
        assert all(not item.comparable for item in report.teams)
        assert all(item.offensive_rating_delta is None for item in report.teams)
        assert report.mean_absolute_offensive_delta is None
    finally:
        engine.dispose()


def test_shadow_comparison_uses_same_strict_cutoff_for_late_corrections():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session)
            for team, opponent, points in (
                ("opaque-a", "opaque-b", 300),
                ("opaque-b", "opaque-a", 1),
            ):
                session.add(NBATeamGameObservation(
                    provider="feed-a", provider_game_id="opaque-game-0",
                    provider_team_id=team, opponent_provider_team_id=opponent,
                    game_date=dt.datetime(2026, 12, 20, 20, tzinfo=UTC),
                    observed_at=CUTOFF + dt.timedelta(hours=1), status="final",
                    points=points, field_goals_attempted=85,
                    free_throws_attempted=20, offensive_rebounds=10,
                    turnovers=12, normalizer_version="norm-v2",
                ))
            session.flush()
            report = _run(session)
        assert report.comparable_teams == 2
        assert report.mean_absolute_offensive_delta == pytest.approx(0)
        assert report.mean_absolute_defensive_delta == pytest.approx(0)
        assert report.mean_absolute_pace_delta == pytest.approx(0)
    finally:
        engine.dispose()


@pytest.mark.parametrize("kwargs", [
    {"cutoff": CUTOFF.replace(tzinfo=None)},
    {"team_identity_pairs": ()},
    {"team_identity_pairs": (("opaque-a", 1), ("opaque-a", 2))},
    {"team_identity_pairs": (("opaque-a", True),)},
    {"providers": ()},
    {"providers": ("feed-a", "feed-b")},
])
def test_shadow_comparison_rejects_ambiguous_or_invalid_inputs(kwargs):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session)
            args = dict(
                provider="feed-a", providers=("feed-a",),
                team_identity_pairs=(("opaque-a", 1),),
                cutoff=CUTOFF, min_team_games=1, min_league_games=1,
            )
            args.update(kwargs)
            with pytest.raises(ValueError):
                compare_nba_efficiency_sources(session, **args)
    finally:
        engine.dispose()



def test_shadow_window_evaluates_each_cutoff_without_lookahead():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    later_cutoff = CUTOFF + dt.timedelta(days=1)
    try:
        with Session(engine) as session:
            _seed(session)
            # A correction is unknown at the first cutoff but known at the second.
            for team, opponent, points in (
                ("opaque-a", "opaque-b", 300),
                ("opaque-b", "opaque-a", 1),
            ):
                session.add(NBATeamGameObservation(
                    provider="feed-a", provider_game_id="opaque-game-0",
                    provider_team_id=team, opponent_provider_team_id=opponent,
                    game_date=dt.datetime(2026, 12, 20, 20, tzinfo=UTC),
                    observed_at=CUTOFF + dt.timedelta(hours=6), status="final",
                    points=points, field_goals_attempted=85,
                    free_throws_attempted=20, offensive_rebounds=10,
                    turnovers=12, normalizer_version="norm-v2",
                ))
            session.flush()
            report = evaluate_nba_efficiency_shadow_windows(
                session,
                provider="feed-a",
                providers=("feed-a",),
                team_identity_pairs=(("opaque-a", 1), ("opaque-b", 2)),
                cutoffs=(later_cutoff, CUTOFF),
                min_team_games=5,
                min_league_games=5,
            )
        assert report.requested_cutoffs == 2
        assert report.completed_cutoffs == 2
        assert report.start == CUTOFF
        assert report.end == later_cutoff
        assert report.requested_team_observations == 4
        assert report.comparable_team_observations == 4
        assert report.team_coverage == pytest.approx(1.0)
        assert report.mean_absolute_offensive_delta == pytest.approx(0)
        assert report.mean_absolute_defensive_delta == pytest.approx(0)
        assert report.mean_absolute_pace_delta == pytest.approx(0)
        assert report.comparable_league_cutoffs == 2
        assert report.cutoff_reports[0].cutoff == CUTOFF
        assert report.cutoff_reports[1].cutoff == later_cutoff
        # The correction changes the second cutoff's source metrics, not the first.
        assert report.cutoff_reports[0].teams[0].provider_offensive_rating != (
            report.cutoff_reports[1].teams[0].provider_offensive_rating
        )
    finally:
        engine.dispose()


@pytest.mark.parametrize("cutoffs", [(), (CUTOFF, CUTOFF)])
def test_shadow_window_rejects_empty_or_duplicate_cutoffs(cutoffs):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session)
            with pytest.raises(ValueError):
                evaluate_nba_efficiency_shadow_windows(
                    session,
                    provider="feed-a",
                    team_identity_pairs=(("opaque-a", 1),),
                    cutoffs=cutoffs,
                    min_team_games=1,
                    min_league_games=1,
                )
    finally:
        engine.dispose()


def test_shadow_comparison_withholds_deltas_when_game_populations_differ():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session, unresolved_game_index=0)
            report = _run(session)
        assert report.provider_missing_teams == 0
        assert report.canonical_missing_teams == 0
        assert report.comparable_teams == 0
        assert report.league_same_game_population is False
        assert report.league_offensive_rating_delta is None
        assert report.league_pace_delta is None
        for team in report.teams:
            assert team.provider_games == 6
            assert team.canonical_games == 5
            assert team.same_game_population is False
            assert team.comparable is False
            assert team.offensive_rating_delta is None
            assert team.provider_only_games
    finally:
        engine.dispose()



def test_claim_driven_shadow_discovers_verified_team_mappings():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session)
            report = evaluate_nba_efficiency_shadow_from_claims(
                session, provider="feed-a", cutoffs=(CUTOFF,),
                min_team_games=5, min_league_games=5,
            )
        cutoff_report = report.cutoff_reports[0]
        assert cutoff_report.observed_provider_team_ids == 2
        assert cutoff_report.verified_team_mappings == 2
        assert cutoff_report.unresolved_team_ids == ()
        assert cutoff_report.conflicting_team_ids == ()
        assert cutoff_report.report is not None
        assert cutoff_report.report.comparable_teams == 2
        assert report.team_coverage == pytest.approx(1.0)
        assert report.verified_team_mapping_coverage == pytest.approx(1.0)
    finally:
        engine.dispose()


def test_claim_driven_shadow_coverage_counts_unresolved_identity_gaps():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session, team_a_status="unresolved")
            report = evaluate_nba_efficiency_shadow_from_claims(
                session, provider="feed-a", cutoffs=(CUTOFF,),
                min_team_games=5, min_league_games=5,
            )
        cutoff_report = report.cutoff_reports[0]
        assert cutoff_report.observed_provider_team_ids == 2
        assert cutoff_report.verified_team_mappings == 1
        assert cutoff_report.unresolved_team_ids == ("opaque-a",)
        # One identity maps, but no canonical game pair is usable while its
        # opponent identity is unresolved. Keep mapping coverage separate from
        # comparable metric coverage.
        assert report.requested_team_observations == 2
        assert report.comparable_team_observations == 0
        assert report.team_coverage == pytest.approx(0.0)
        assert report.verified_team_mapping_coverage == pytest.approx(0.5)
    finally:
        engine.dispose()


def test_claim_driven_shadow_reports_zero_coverage_when_all_identities_unresolved():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session, team_a_status="unresolved", team_b_status="unresolved")
            report = evaluate_nba_efficiency_shadow_from_claims(
                session, provider="feed-a", cutoffs=(CUTOFF,),
                min_team_games=5, min_league_games=5,
            )
        cutoff_report = report.cutoff_reports[0]
        assert cutoff_report.report is None
        assert cutoff_report.observed_provider_team_ids == 2
        assert report.requested_team_observations == 2
        assert report.comparable_team_observations == 0
        assert report.team_coverage == pytest.approx(0.0)
        assert report.verified_team_mapping_coverage == pytest.approx(0.0)
        assert report.mean_absolute_offensive_delta is None
    finally:
        engine.dispose()


def test_claim_driven_shadow_resolves_identity_as_of_each_cutoff():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    later_cutoff = CUTOFF + dt.timedelta(days=1)
    try:
        with Session(engine) as session:
            _seed(session)
            session.add(ProviderIdentityClaimEvent(
                event_id="team-a-later-unresolved", sport="NBA",
                entity_type="team", provider="feed-a", external_id="opaque-a",
                status="unresolved", valid_from=CUTOFF + dt.timedelta(hours=1),
                valid_to=None, recorded_at=CUTOFF + dt.timedelta(hours=1),
                canonical_team_id=None, canonical_match_id=None,
                evidence_ref="sha256:" + "d" * 64, source="test",
                supersedes_event_id="team-a",
            ))
            session.flush()
            report = evaluate_nba_efficiency_shadow_from_claims(
                session, provider="feed-a", cutoffs=(later_cutoff, CUTOFF),
                min_team_games=5, min_league_games=5,
            )
        early, later = report.cutoff_reports
        assert early.cutoff == CUTOFF
        assert early.verified_team_mappings == 2
        assert early.report is not None and early.report.comparable_teams == 2
        assert later.cutoff == later_cutoff
        assert later.verified_team_mappings == 1
        assert later.unresolved_team_ids == ("opaque-a",)
        assert later.report is not None
        assert later.report.requested_teams == 1
        # The surviving team mapping remains comparable on the same historical game population.
        assert later.report.teams[0].provider_team_id == "opaque-b"
        assert later.report.comparable_teams == 1
        assert report.requested_team_observations == 4
        assert report.comparable_team_observations == 3
        assert report.team_coverage == pytest.approx(0.75)
        assert report.verified_team_mapping_coverage == pytest.approx(0.75)
    finally:
        engine.dispose()


def test_claim_driven_shadow_does_not_resolve_two_provider_ids_to_same_team():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session)
            session.add(ProviderIdentityClaimEvent(
                event_id="team-a-alias", sport="NBA", entity_type="team",
                provider="feed-a", external_id="opaque-a-alias", status="verified",
                valid_from=dt.datetime(2026, 11, 1, tzinfo=UTC), valid_to=None,
                recorded_at=dt.datetime(2026, 11, 1, tzinfo=UTC),
                canonical_team_id=1, canonical_match_id=None,
                evidence_ref="sha256:" + "e" * 64, source="test",
            ))
            session.add(NBATeamGameObservation(
                provider="feed-a", provider_game_id="alias-only-game",
                provider_team_id="opaque-a-alias", opponent_provider_team_id="opaque-b",
                game_date=dt.datetime(2026, 12, 19, 20, tzinfo=UTC),
                observed_at=dt.datetime(2026, 12, 19, 22, tzinfo=UTC),
                status="final", points=100, field_goals_attempted=80,
                free_throws_attempted=20, offensive_rebounds=10,
                turnovers=10, normalizer_version="norm-v1",
            ))
            session.flush()
            report = evaluate_nba_efficiency_shadow_from_claims(
                session, provider="feed-a", cutoffs=(CUTOFF,),
                min_team_games=1, min_league_games=1,
            )
        cutoff_report = report.cutoff_reports[0]
        assert cutoff_report.verified_team_mappings == 1
        assert cutoff_report.duplicate_canonical_team_ids == (1,)
        assert cutoff_report.report is not None
        assert cutoff_report.report.requested_teams == 1
        assert cutoff_report.report.teams[0].provider_team_id == "opaque-b"
    finally:
        engine.dispose()



def test_shadow_withholds_deltas_when_one_match_has_two_provider_game_ids():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session)
            game_date = dt.datetime(2026, 12, 20, 20, tzinfo=UTC)
            session.add(ProviderIdentityClaimEvent(
                event_id="duplicate-game-claim", sport="NBA", entity_type="game",
                provider="feed-a", external_id="opaque-game-alias", status="verified",
                valid_from=game_date - dt.timedelta(days=1), valid_to=None,
                recorded_at=game_date - dt.timedelta(hours=1),
                canonical_team_id=None, canonical_match_id=100,
                evidence_ref="sha256:" + "f" * 64, source="test",
            ))
            for team, opponent, points in (
                ("opaque-a", "opaque-b", 110),
                ("opaque-b", "opaque-a", 100),
            ):
                session.add(NBATeamGameObservation(
                    provider="feed-a", provider_game_id="opaque-game-alias",
                    provider_team_id=team, opponent_provider_team_id=opponent,
                    game_date=game_date, observed_at=game_date + dt.timedelta(hours=2),
                    status="final", points=points, field_goals_attempted=85,
                    free_throws_attempted=20, offensive_rebounds=10,
                    turnovers=12, normalizer_version="norm-v1",
                ))
            session.flush()
            report = _run(session)
        assert report.comparable_teams == 0
        assert report.league_same_game_population is False
        assert report.league_offensive_rating_delta is None
        assert all(item.same_game_population is False for item in report.teams)
        assert all(item.offensive_rating_delta is None for item in report.teams)
    finally:
        engine.dispose()
