import datetime as dt

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.fixture_stats_worker import sync_fixture_stats
from app.models import FixtureStatsSync, Match, Team, TeamStat

UTC = dt.timezone.utc
KICKOFF = dt.datetime(2025, 9, 10, 19, tzinfo=UTC)


class FakeStatsApi:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def fixture_stats(self, fixture_id):
        self.calls.append(fixture_id)
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def _setup():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        home = Team(sport="SOC", name="Home FC", short="HOME", api_id=101)
        away = Team(sport="SOC", name="Away FC", short="AWAY", api_id=202)
        db.add_all([home, away])
        db.flush()
        match = Match(
            sport="SOC", league="epl", ext_id="af-9001",
            fixture_id=9001, home_id=home.id, away_id=away.id,
            kickoff=KICKOFF, status="final", home_score=2, away_score=1,
        )
        db.add(match)
        db.commit()
    return engine


def test_worker_fetches_once_and_upserts_both_team_rows():
    engine = _setup()
    api = FakeStatsApi([{
        101: {"xg": 1.7, "corners": 6, "cards": 2},
        202: {"xg": 0.8, "corners": 3, "cards": 4},
    }])
    with Session(engine) as db:
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["checked"] == result["fetched"] == result["complete"] == 1
        db.commit()
        rows = db.scalars(select(TeamStat).where(TeamStat.fixture_id == 9001).order_by(TeamStat.venue)).all()
        assert len(rows) == 2
        home = next(row for row in rows if row.venue == "H")
        away = next(row for row in rows if row.venue == "A")
        assert (home.gf, home.ga, home.xg_for, home.xg_against) == (2, 1, 1.7, 0.8)
        assert (away.gf, away.ga, away.xg_for, away.xg_against) == (1, 2, 0.8, 1.7)
        assert (home.corners, away.corners) == (6, 3)
        state = db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9001))
        assert state.status == "complete"
        assert state.attempts == 1

        again = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert again["skipped"] == 1
        assert api.calls == [9001]
    engine.dispose()


def test_provider_omission_is_not_retried_every_run_and_valid_values_are_preserved():
    engine = _setup()
    api = FakeStatsApi([
        {101: {"xg": 1.4, "corners": 5}, 202: {"xg": None, "corners": 2}},
        {101: {"xg": 1.5, "corners": 7}, 202: {"xg": 0.9, "corners": 3}},
    ])
    with Session(engine) as db:
        first = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert first["provider_omitted"] == 1
        db.commit()
        state = db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9001))
        assert state.status == "provider_omitted"
        assert state.provider_omitted is True
        assert state.next_retry_at == KICKOFF + dt.timedelta(days=7)

        early = sync_fixture_stats(
            db, league="epl", season=2025, api=api, at=KICKOFF + dt.timedelta(days=2)
        )
        assert early["skipped"] == 1
        assert api.calls == [9001]

        later = sync_fixture_stats(
            db, league="epl", season=2025, api=api, at=KICKOFF + dt.timedelta(days=8)
        )
        assert later["complete"] == 1
        db.commit()
        rows = db.scalars(select(TeamStat).where(TeamStat.fixture_id == 9001)).all()
        home = next(row for row in rows if row.venue == "H")
        away = next(row for row in rows if row.venue == "A")
        # Valid previous xG remains until a valid replacement arrives; then values update.
        assert (home.xg_for, away.xg_for) == (1.5, 0.9)
        assert (home.corners, away.corners) == (7, 3)
        assert api.calls == [9001, 9001]
    engine.dispose()


def test_transient_provider_error_uses_exponential_backoff():
    from app.ingest.base import SourceError

    engine = _setup()
    api = FakeStatsApi([SourceError("temporary provider outage"), {
        101: {"xg": 1.2}, 202: {"xg": 0.6},
    }])
    with Session(engine) as db:
        first = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert first["failed"] == 1
        db.commit()
        state = db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9001))
        assert state.status == "failed"
        assert state.next_retry_at == KICKOFF + dt.timedelta(hours=1)

        too_soon = sync_fixture_stats(
            db, league="epl", season=2025, api=api, at=KICKOFF + dt.timedelta(minutes=30)
        )
        assert too_soon["skipped"] == 1
        assert api.calls == [9001]

        retried = sync_fixture_stats(
            db, league="epl", season=2025, api=api, at=KICKOFF + dt.timedelta(hours=2)
        )
        assert retried["complete"] == 1
        assert api.calls == [9001, 9001]
    engine.dispose()


def test_worker_rejects_invalid_batch_size():
    import pytest

    engine = _setup()
    with Session(engine) as db:
        with pytest.raises(ValueError, match="between 1 and 100"):
            sync_fixture_stats(db, league="epl", season=2025, max_fixtures=0, api=FakeStatsApi([]))
    engine.dispose()


def test_worker_does_not_overwrite_identity_conflicting_team_stat():
    import pytest

    engine = _setup()
    with Session(engine) as db:
        match = db.scalar(select(Match).where(Match.fixture_id == 9001))
        home = db.get(Team, match.home_id)
        db.add(TeamStat(
            team_id=home.id, fixture_id=9001, date=KICKOFF, venue="A",
            opponent="Wrong Opponent", gf=1, ga=2, xg_for=1.1,
            xg_against=0.7, source="api_football", updated_at=KICKOFF,
        ))
        db.commit()

        api = FakeStatsApi([{101: {"xg": 1.3}, 202: {"xg": 0.7}}])
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["failed"] == 1
        db.commit()
        row = db.scalar(select(TeamStat).where(TeamStat.team_id == home.id))
        assert (row.venue, row.opponent, row.xg_for) == ("A", "Wrong Opponent", 1.1)
        state = db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9001))
        assert state.status == "failed"
        assert "identity conflicts" in state.error
    engine.dispose()
