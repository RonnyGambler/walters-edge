"""WaltersCore injury inputs must be fresh and available before the target kickoff."""
import datetime as dt

import tests._shims  # noqa: F401
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.pipeline import Data
from app.models import InjuryRec, Team

UTC = dt.timezone.utc


def test_players_uses_only_fresh_pre_kickoff_injury_snapshots():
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
                is_qb=False, value=4.5, backup_value=2.0, source="test",
                fetched_at=kickoff - dt.timedelta(hours=2),
            ),
            InjuryRec(
                team_id=team.id, player="At lower freshness boundary", status="doubtful",
                is_qb=False, value=3.0, source="test",
                fetched_at=kickoff - dt.timedelta(hours=36),
            ),
            InjuryRec(
                team_id=team.id, player="At kickoff", status="out",
                is_qb=False, value=9.0, source="test", fetched_at=kickoff,
            ),
            InjuryRec(
                team_id=team.id, player="Post kickoff", status="out",
                is_qb=False, value=9.0, source="test",
                fetched_at=kickoff + dt.timedelta(minutes=1),
            ),
            InjuryRec(
                team_id=team.id, player="Stale report", status="out",
                is_qb=False, value=9.0, source="test",
                fetched_at=kickoff - dt.timedelta(hours=37),
            ),
        ])
        db.commit()

        data = Data.__new__(Data)
        data.db = db
        players = data.players({"kickoff": kickoff, "hid": team.id, "aid": -1})

        assert players == [
            {"t": "h", "v": 4.5, "bk": 2.0, "st": "Out", "key": False},
            {"t": "h", "v": 3.0, "bk": 0.0, "st": "Doubtful", "key": False},
        ]


def test_players_normalizes_naive_kickoff_as_utc():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    kickoff = dt.datetime(2026, 12, 30, 18, 0)

    with Session(engine) as db:
        team = Team(sport="SOC", name="Example FC", short="Example FC")
        db.add(team)
        db.flush()
        db.add(InjuryRec(
            team_id=team.id, player="Fresh report", status="out",
            is_qb=False, value=1.0, source="test",
            fetched_at=kickoff.replace(tzinfo=UTC) - dt.timedelta(hours=1),
        ))
        db.commit()

        data = Data.__new__(Data)
        data.db = db
        players = data.players({"kickoff": kickoff, "hid": team.id, "aid": -1})

        assert len(players) == 1
        assert players[0]["v"] == 1.0
