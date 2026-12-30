"""Injury snapshots must be fresh and known strictly before the target kickoff."""
import datetime as dt

import pytest
import tests._shims  # noqa: F401
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import InjuryRec, Team
from app.pipeline import team_state

UTC = dt.timezone.utc


def test_team_state_uses_only_fresh_pre_kickoff_injury_snapshots():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    kickoff = dt.datetime(2026, 12, 30, 18, 0, tzinfo=UTC)

    with Session(engine) as db:
        team = Team(sport="SOC", name="Example FC", short="Example FC")
        db.add(team)
        db.flush()

        db.add_all([
            InjuryRec(
                team_id=team.id, player="Fresh report", status="out",
                is_qb=False, value=0.0, source="test",
                fetched_at=kickoff - dt.timedelta(hours=2),
            ),
            InjuryRec(
                team_id=team.id, player="Post kickoff report", status="out",
                is_qb=False, value=0.0, source="test",
                fetched_at=kickoff + dt.timedelta(minutes=1),
            ),
            InjuryRec(
                team_id=team.id, player="Stale report", status="out",
                is_qb=False, value=0.0, source="test",
                fetched_at=kickoff - dt.timedelta(hours=37),
            ),
        ])
        db.commit()

        state = team_state(
            db, team,
            type("TargetMatch", (), {"kickoff": kickoff})(),
            True,
        )

        assert [inj.player for inj in state.injuries] == ["Fresh report"]


def test_team_state_excludes_snapshot_at_exact_kickoff():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    kickoff = dt.datetime(2026, 12, 30, 18, 0, tzinfo=UTC)

    with Session(engine) as db:
        team = Team(sport="SOC", name="Example FC", short="Example FC")
        db.add(team)
        db.flush()
        db.add(InjuryRec(
            team_id=team.id, player="At kickoff", status="out",
            is_qb=False, value=0.0, source="test", fetched_at=kickoff,
        ))
        db.commit()

        state = team_state(
            db, team,
            type("TargetMatch", (), {"kickoff": kickoff})(),
            True,
        )
        assert state.injuries == []
