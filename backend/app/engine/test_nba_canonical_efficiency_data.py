import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.nba_efficiency_data import (
    load_canonical_nba_league_efficiency,
    load_canonical_nba_team_efficiency,
)
from app.models import Match, NBATeamGameObservation, ProviderIdentityClaimEvent, Team

UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 29, 12, tzinfo=UTC)


def _seed(session, games=6):
    session.add_all([
        Team(id=1, sport="NBA", name="Canonical A", short="CA", roof=""),
        Team(id=2, sport="NBA", name="Canonical B", short="CB", roof=""),
    ])
    session.flush()
    session.add_all([
        ProviderIdentityClaimEvent(
            event_id="team-a", sport="NBA", entity_type="team", provider="feed-a",
            external_id="opaque-a", status="verified",
            valid_from=dt.datetime(2026, 11, 1, tzinfo=UTC), valid_to=None,
            recorded_at=dt.datetime(2026, 11, 1, tzinfo=UTC),
            canonical_team_id=1, canonical_match_id=None,
            evidence_ref="sha256:" + "a" * 64, source="test",
        ),
        ProviderIdentityClaimEvent(
            event_id="team-b", sport="NBA", entity_type="team", provider="feed-a",
            external_id="opaque-b", status="verified",
            valid_from=dt.datetime(2026, 11, 1, tzinfo=UTC), valid_to=None,
            recorded_at=dt.datetime(2026, 11, 1, tzinfo=UTC),
            canonical_team_id=2, canonical_match_id=None,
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
            provider="feed-a", external_id=game_id, status="verified",
            valid_from=game_date - dt.timedelta(days=1), valid_to=None,
            recorded_at=game_date - dt.timedelta(hours=1),
            canonical_team_id=None, canonical_match_id=match_id,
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


def test_canonical_team_efficiency_uses_verified_team_identity_and_preserves_provenance():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session)
            result = load_canonical_nba_team_efficiency(
                session, 1, CUTOFF, providers=("feed-a",), min_games=5,
            )
        assert result is not None
        assert result.canonical_team_id == 1
        assert result.games == 6
        assert result.match_ids == tuple(range(105, 99, -1))
        assert result.providers == ("feed-a",)
        assert result.normalizer_versions == ("norm-v1",)
        assert result.offensive_rating > 0
        assert result.defensive_rating > 0
        assert result.pace > 0
    finally:
        engine.dispose()


def test_canonical_league_efficiency_uses_unique_verified_matches():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session, games=6)
            result = load_canonical_nba_league_efficiency(
                session, CUTOFF, providers=("feed-a",), min_games=5,
            )
        assert result is not None
        assert result.games == 6
        assert len(set(result.match_ids)) == 6
        assert result.providers == ("feed-a",)
        assert result.normalizer_versions == ("norm-v1",)
    finally:
        engine.dispose()


def test_canonical_team_efficiency_fails_closed_below_minimum_history():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            _seed(session, games=4)
            assert load_canonical_nba_team_efficiency(
                session, 1, CUTOFF, providers=("feed-a",), min_games=5,
            ) is None
    finally:
        engine.dispose()


def test_canonical_efficiency_rejects_invalid_team_and_empty_provider_scope():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            with pytest.raises(ValueError, match="positive integer"):
                load_canonical_nba_team_efficiency(
                    session, True, CUTOFF, providers=("feed-a",),
                )
            with pytest.raises(ValueError, match="explicit provider"):
                load_canonical_nba_team_efficiency(
                    session, 1, CUTOFF, providers=(),
                )
    finally:
        engine.dispose()
