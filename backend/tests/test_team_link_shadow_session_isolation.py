"""Database-session isolation for the pure provider team-link shadow observer.

These tests deliberately do not wire the observer into production writers. They
prove that shadow classification can inspect values adjacent to a SQLAlchemy
unit of work without adding, dirtying, deleting, or flushing ORM state.
"""
import tests._shims  # noqa: F401

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Team
from app.providers.odds.team_link_shadow_observer import (
    observe_api_football_soccer_team_link,
)


def make_engine():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def assert_session_unchanged(db, *, new_before, dirty_before, deleted_before):
    assert set(db.new) == new_before
    assert set(db.dirty) == dirty_before
    assert set(db.deleted) == deleted_before


def test_existing_legacy_team_observation_does_not_dirty_or_flush_orm_state():
    engine = make_engine()
    try:
        with Session(engine) as db:
            team = Team(sport="SOC", name="Legacy Club", short="Legacy", api_id=3301, city="Leeds")
            db.add(team)
            db.commit()
            team = db.scalar(select(Team).where(Team.name == "Legacy Club"))
            before = (team.api_id, team.city, team.name, team.short)
            state = (set(db.new), set(db.dirty), set(db.deleted))

            result = observe_api_football_soccer_team_link(
                canonical_team_id=team.id,
                incoming_api_id=3301,
                existing_api_id=team.api_id,
                source_boundary="pipeline.attach_fixtures",
                observed_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            )

            assert result.decision.policy.status == "legacy_unknown"
            assert result.event is not None
            assert (team.api_id, team.city, team.name, team.short) == before
            assert_session_unchanged(db, new_before=state[0], dirty_before=state[1], deleted_before=state[2])
            db.flush()
            db.expire_all()
            stored = db.scalar(select(Team).where(Team.id == team.id))
            assert (stored.api_id, stored.city, stored.name, stored.short) == before
    finally:
        engine.dispose()


def test_missing_backfill_team_observation_does_not_create_canonical_team():
    engine = make_engine()
    try:
        with Session(engine) as db:
            result = observe_api_football_soccer_team_link(
                canonical_team_id=None,
                incoming_api_id=4401,
                existing_api_id=None,
                source_boundary="historical_backfill._team",
                observed_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            )

            assert result.decision.policy.status == "candidate_only"
            assert result.event is not None
            assert result.event.canonical_team_id is None
            assert list(db.scalars(select(Team))) == []
            assert not db.new
            assert not db.dirty
            assert not db.deleted
    finally:
        engine.dispose()


def test_conflicting_legacy_team_observation_preserves_both_ids_without_mutation():
    engine = make_engine()
    try:
        with Session(engine) as db:
            team = Team(sport="SOC", name="Conflict Club", short="Conflict", api_id=5502)
            db.add(team)
            db.commit()
            team = db.scalar(select(Team).where(Team.name == "Conflict Club"))
            state = (set(db.new), set(db.dirty), set(db.deleted))

            result = observe_api_football_soccer_team_link(
                canonical_team_id=team.id,
                incoming_api_id=5503,
                existing_api_id=team.api_id,
                source_boundary="pipeline.ingest_results",
                observed_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            )

            assert result.decision.policy.status == "conflict"
            assert result.event.incoming_provider_team_id == "5503"
            assert result.event.existing_legacy_provider_team_id == "5502"
            assert team.api_id == 5502
            assert_session_unchanged(db, new_before=state[0], dirty_before=state[1], deleted_before=state[2])
    finally:
        engine.dispose()


def test_unknown_boundary_returns_no_event_and_does_not_change_session():
    engine = make_engine()
    try:
        with Session(engine) as db:
            team = Team(sport="SOC", name="Boundary Club", short="Boundary", api_id=None)
            db.add(team)
            db.commit()
            team = db.scalar(select(Team).where(Team.name == "Boundary Club"))
            state = (set(db.new), set(db.dirty), set(db.deleted))

            result = observe_api_football_soccer_team_link(
                canonical_team_id=team.id,
                incoming_api_id=6601,
                existing_api_id=team.api_id,
                source_boundary="pipeline.unreviewed_callsite",
                observed_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            )

            assert result.decision.policy.status == "candidate_only"
            assert result.event is None
            assert team.api_id is None
            assert_session_unchanged(db, new_before=state[0], dirty_before=state[1], deleted_before=state[2])
    finally:
        engine.dispose()
