import datetime as dt

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.nba_canonical_observation_projection import (
    load_canonical_nba_observation_pairs,
)
from app.models import (
    Match,
    NBATeamGameObservation,
    ProviderIdentityClaimEvent,
    Team,
)

UTC = dt.timezone.utc
GAME_DATE = dt.datetime(2026, 12, 20, 20, tzinfo=UTC)
OBSERVED_AT = dt.datetime(2026, 12, 21, 12, tzinfo=UTC)
KNOWN_AT = dt.datetime(2026, 12, 22, 12, tzinfo=UTC)
AS_OF = dt.datetime(2026, 12, 29, 12, tzinfo=UTC)


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return engine


def _seed(session, *, away_target=2, away_status="verified"):
    session.add_all([
        Team(id=1, sport="NBA", name="Canonical Home", short="CH", roof=""),
        Team(id=2, sport="NBA", name="Canonical Away", short="CA", roof=""),
        Match(
            id=10, sport="NBA", league="NBA", ext_id="canonical-game-10",
            home_id=1, away_id=2, kickoff=GAME_DATE, status="final",
        ),
    ])
    claims = [
        ("game-claim", "game", "provider-game", "verified", None, 10),
        ("home-claim", "team", "provider-home", "verified", 1, None),
        ("away-claim", "team", "provider-away", away_status, away_target if away_status == "verified" else None, None),
    ]
    for event_id, entity_type, external_id, status, team_id, match_id in claims:
        session.add(ProviderIdentityClaimEvent(
            event_id=event_id, sport="NBA", entity_type=entity_type,
            provider="feed-a", external_id=external_id, status=status,
            valid_from=GAME_DATE - dt.timedelta(days=1), valid_to=None,
            recorded_at=GAME_DATE - dt.timedelta(hours=1),
            canonical_team_id=team_id, canonical_match_id=match_id,
            evidence_ref="sha256:" + "a" * 64, source="test-fixture",
        ))
    for team, opponent, points in (
        ("provider-home", "provider-away", 110),
        ("provider-away", "provider-home", 100),
    ):
        session.add(NBATeamGameObservation(
            provider="feed-a", provider_game_id="provider-game",
            provider_team_id=team, opponent_provider_team_id=opponent,
            game_date=GAME_DATE, observed_at=OBSERVED_AT, status="final",
            points=points, field_goals_attempted=85,
            free_throws_attempted=20, offensive_rebounds=10,
            turnovers=12, normalizer_version="norm-v1",
        ))
    session.flush()


def test_projection_emits_verified_canonical_pair_with_provenance():
    engine = _session()
    try:
        with Session(engine) as session:
            _seed(session)
            before = session.query(NBATeamGameObservation).count()
            result = load_canonical_nba_observation_pairs(
                session, provider="feed-a", as_of=AS_OF, known_at=KNOWN_AT,
            )
            after = session.query(NBATeamGameObservation).count()
            source_team_by_id = {
                row.id: row.provider_team_id
                for row in session.query(NBATeamGameObservation).all()
            }
        assert len(result) == 1
        pair = result[0]
        assert pair.canonical_match_id == 10
        # IDs align with observation_ids in deterministic provider-team-ID order.
        assert pair.canonical_team_ids == (2, 1)
        assert tuple(source_team_by_id[row_id] for row_id in pair.observation_ids) == (
            "provider-away", "provider-home",
        )
        assert pair.provider == "feed-a"
        assert pair.provider_game_id == "provider-game"
        assert pair.normalizer_version == "norm-v1"
        assert pair.observed_at == OBSERVED_AT
        assert before == after == 2
    finally:
        engine.dispose()


def test_projection_excludes_pair_with_mixed_observation_timestamp():
    engine = _session()
    try:
        with Session(engine) as session:
            _seed(session)
            row = session.query(NBATeamGameObservation).filter_by(
                provider_team_id="provider-away"
            ).one()
            row.observed_at = OBSERVED_AT + dt.timedelta(minutes=1)
            session.flush()
            result = load_canonical_nba_observation_pairs(
                session, provider="feed-a", as_of=AS_OF, known_at=KNOWN_AT,
            )
        assert result == ()
    finally:
        engine.dispose()


def test_projection_excludes_unresolved_team_identity():
    engine = _session()
    try:
        with Session(engine) as session:
            _seed(session, away_status="unresolved", away_target=None)
            result = load_canonical_nba_observation_pairs(
                session, provider="feed-a", as_of=AS_OF, known_at=KNOWN_AT,
            )
        assert result == ()
    finally:
        engine.dispose()


def test_projection_respects_strict_known_at_for_observations():
    engine = _session()
    try:
        with Session(engine) as session:
            _seed(session)
            result = load_canonical_nba_observation_pairs(
                session, provider="feed-a", as_of=AS_OF, known_at=OBSERVED_AT,
            )
        assert result == ()
    finally:
        engine.dispose()


def test_projection_excludes_pair_with_mixed_normalizer_versions():
    engine = _session()
    try:
        with Session(engine) as session:
            _seed(session)
            row = session.query(NBATeamGameObservation).filter_by(
                provider_team_id="provider-away"
            ).one()
            row.normalizer_version = "norm-v2"
            session.flush()
            result = load_canonical_nba_observation_pairs(
                session, provider="feed-a", as_of=AS_OF, known_at=KNOWN_AT,
            )
        assert result == ()
    finally:
        engine.dispose()


def test_provider_namespace_isolation_for_same_opaque_ids():
    engine = _session()
    try:
        with Session(engine) as session:
            _seed(session)
            for team, opponent in (
                ("provider-home", "provider-away"),
                ("provider-away", "provider-home"),
            ):
                session.add(NBATeamGameObservation(
                    provider="feed-b", provider_game_id="provider-game",
                    provider_team_id=team, opponent_provider_team_id=opponent,
                    game_date=GAME_DATE, observed_at=OBSERVED_AT, status="final",
                    points=100, field_goals_attempted=85,
                    free_throws_attempted=20, offensive_rebounds=10,
                    turnovers=12, normalizer_version="norm-v1",
                ))
            session.flush()
            result = load_canonical_nba_observation_pairs(
                session, provider="feed-b", as_of=AS_OF, known_at=KNOWN_AT,
            )
        assert result == ()
    finally:
        engine.dispose()


def test_projection_rejects_naive_as_of_cutoff():
    engine = _session()
    try:
        with Session(engine) as session:
            with pytest.raises(ValueError, match="timezone-aware"):
                load_canonical_nba_observation_pairs(
                    session, provider="feed-a", as_of=AS_OF.replace(tzinfo=None),
                    known_at=KNOWN_AT,
                )
    finally:
        engine.dispose()


def test_projection_rejects_naive_known_at_cutoff():
    engine = _session()
    try:
        with Session(engine) as session:
            with pytest.raises(ValueError, match="timezone-aware"):
                load_canonical_nba_observation_pairs(
                    session, provider="feed-a", as_of=AS_OF,
                    known_at=KNOWN_AT.replace(tzinfo=None),
                )
    finally:
        engine.dispose()


def test_latest_non_final_correction_does_not_resurrect_older_final_row():
    engine = _session()
    try:
        with Session(engine) as session:
            _seed(session)
            session.add(NBATeamGameObservation(
                provider="feed-a", provider_game_id="provider-game",
                provider_team_id="provider-home",
                opponent_provider_team_id="provider-away",
                game_date=GAME_DATE,
                observed_at=OBSERVED_AT + dt.timedelta(minutes=1),
                status="scheduled", points=110, field_goals_attempted=85,
                free_throws_attempted=20, offensive_rebounds=10,
                turnovers=12, normalizer_version="norm-v2",
            ))
            session.flush()
            result = load_canonical_nba_observation_pairs(
                session, provider="feed-a", as_of=AS_OF, known_at=KNOWN_AT,
            )
        assert result == ()
    finally:
        engine.dispose()
