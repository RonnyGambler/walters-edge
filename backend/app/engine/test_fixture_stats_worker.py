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
        assert state.next_retry_at.replace(tzinfo=UTC) == KICKOFF + dt.timedelta(days=7)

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
        assert state.next_retry_at.replace(tzinfo=UTC) == KICKOFF + dt.timedelta(hours=1)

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
        for invalid in (0, True):
            with pytest.raises(ValueError, match="between 1 and 100"):
                sync_fixture_stats(db, league="epl", season=2025, max_fixtures=invalid, api=FakeStatsApi([]))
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

        api = FakeStatsApi([
        {101: {"xg": 1.3}, 202: {"xg": 0.7}},
        {101: {"xg": 1.3}, 202: {"xg": 0.7}},
    ])
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["failed"] == 1
        db.commit()
        row = db.scalar(select(TeamStat).where(TeamStat.team_id == home.id))
        assert (row.venue, row.opponent, row.xg_for) == ("A", "Wrong Opponent", 1.1)
        state = db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9001))
        assert state.status == "failed"
        assert "identity conflicts" in state.error
    engine.dispose()


def test_stats_rows_and_retry_state_rollback_together():
    engine = _setup()
    api = FakeStatsApi([
        {101: {"xg": 1.3}, 202: {"xg": 0.7}},
        {101: {"xg": 1.3}, 202: {"xg": 0.7}},
    ])
    with Session(engine) as db:
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["complete"] == 1
        db.rollback()
        assert db.scalar(select(TeamStat).where(TeamStat.fixture_id == 9001)) is None
        assert db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9001)) is None
        retry = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert retry["complete"] == 1
        db.commit()
        assert len(db.scalars(select(TeamStat).where(TeamStat.fixture_id == 9001)).all()) == 2
    engine.dispose()


def test_postgres_concurrent_workers_fetch_one_fixture_once():
    import os
    import threading
    import uuid
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    import pytest
    from sqlalchemy import create_engine, delete
    from app.models import FixtureStatsSync

    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url.startswith(("postgresql://", "postgresql+")):
        pytest.skip("requires PostgreSQL row-level locking")
    engine = create_engine(database_url, pool_size=3, max_overflow=0)
    tag = uuid.uuid4().hex[:8]
    fixture_id = (int(tag, 16) % 20_000_000) + 30_000_000
    home_api_id = (int(tag, 16) % 100_000_000) * 2 + 1
    away_api_id = home_api_id + 1
    league = f"ci-{tag}"
    entered = threading.Event()
    release = threading.Event()
    second_started = threading.Event()
    calls = []

    class BlockingApi:
        def fixture_stats(self, requested_fixture_id):
            calls.append(requested_fixture_id)
            entered.set()
            assert release.wait(timeout=10)
            return {
                home_api_id: {"xg": 1.4, "corners": 5},
                away_api_id: {"xg": 0.8, "corners": 3},
            }

    api = BlockingApi()
    try:
        with Session(engine) as db:
            home = Team(sport="SOC", name=f"Home {tag}", short="H", api_id=home_api_id)
            away = Team(sport="SOC", name=f"Away {tag}", short="A", api_id=away_api_id)
            db.add_all([home, away])
            db.flush()
            match = Match(
                sport="SOC", league=league, ext_id=f"af-{fixture_id}",
                fixture_id=fixture_id, home_id=home.id, away_id=away.id,
                kickoff=KICKOFF, status="final", home_score=2, away_score=1,
            )
            db.add(match)
            db.commit()

        def worker(mark_started=False):
            if mark_started:
                second_started.set()
            with Session(engine) as db:
                result = sync_fixture_stats(
                    db, league=league, season=2025, api=api, at=KICKOFF
                )
                db.commit()
                return result

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(worker)
            assert entered.wait(timeout=5)
            second = pool.submit(worker, True)
            assert second_started.wait(timeout=2)
            with pytest.raises(TimeoutError):
                second.result(timeout=0.2)
            release.set()
            first_result = first.result(timeout=10)
            second_result = second.result(timeout=10)

        assert first_result["complete"] == 1
        assert second_result["skipped"] == 1
        assert calls == [fixture_id]
    finally:
        release.set()
        with Session(engine) as cleanup:
            cleanup.execute(delete(TeamStat).where(TeamStat.fixture_id == fixture_id))
            cleanup.execute(delete(FixtureStatsSync).where(FixtureStatsSync.fixture_id == fixture_id))
            cleanup.execute(delete(Match).where(Match.league == league))
            cleanup.execute(delete(Team).where(Team.name.in_([f"Home {tag}", f"Away {tag}"])))
            cleanup.commit()
        engine.dispose()


def test_daily_api_budget_exhaustion_stops_the_batch():
    from app.ingest.base import SourceError

    engine = _setup()
    with Session(engine) as db:
        home = db.scalar(select(Team).where(Team.api_id == 101))
        away = db.scalar(select(Team).where(Team.api_id == 202))
        db.add(Match(
            sport="SOC", league="epl", ext_id="af-9002",
            fixture_id=9002, home_id=home.id, away_id=away.id,
            kickoff=KICKOFF + dt.timedelta(days=1), status="final",
            home_score=1, away_score=0,
        ))
        db.commit()

        api = FakeStatsApi([
            SourceError("API-Football: presupuesto diario agotado (85/85)"),
            AssertionError("worker must stop after the shared API budget is exhausted"),
        ])
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["failed"] == 1
        assert api.calls == [9002]
        db.commit()
        first = db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9002))
        assert first.next_retry_at.replace(tzinfo=UTC) == KICKOFF + dt.timedelta(days=1)
        assert db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9001)) is None
    engine.dispose()


def test_worker_ignores_fixtures_from_other_providers():
    engine = _setup()
    api = FakeStatsApi([
        {101: {"xg": 1.3}, 202: {"xg": 0.7}},
    ])
    with Session(engine) as db:
        home = db.scalar(select(Team).where(Team.api_id == 101))
        away = db.scalar(select(Team).where(Team.api_id == 202))
        db.add(Match(
            sport="SOC", league="epl", ext_id="other-provider-9002",
            fixture_id=9002, home_id=home.id, away_id=away.id,
            kickoff=KICKOFF + dt.timedelta(days=1), status="final",
            home_score=1, away_score=0,
        ))
        db.commit()
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["complete"] == 1
        assert api.calls == [9001]
        assert db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9002)) is None
    engine.dispose()


def test_worker_skips_ambiguous_duplicate_provider_fixture_ids():
    engine = _setup()
    api = FakeStatsApi([])
    with Session(engine) as db:
        home = db.scalar(select(Team).where(Team.api_id == 101))
        away = db.scalar(select(Team).where(Team.api_id == 202))
        db.add(Match(
            sport="SOC", league="epl", ext_id="af-duplicate-alias",
            fixture_id=9001, home_id=home.id, away_id=away.id,
            kickoff=KICKOFF, status="final", home_score=2, away_score=1,
        ))
        db.commit()
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["skipped"] == 1
        assert result["checked"] == 0
        assert api.calls == []
        assert db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9001)) is None
    engine.dispose()



def test_worker_rejects_boolean_numeric_statistics():
    engine = _setup()
    api = FakeStatsApi([{
        101: {"xg": True, "corners": True, "cards": False},
        202: {"xg": False, "corners": 2, "cards": 1},
    }])
    with Session(engine) as db:
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["provider_omitted"] == 1
        db.commit()
        rows = db.scalars(select(TeamStat).where(TeamStat.fixture_id == 9001)).all()
        assert len(rows) == 2
        assert all(row.xg_for is None and row.xg_against is None for row in rows)
        home = next(row for row in rows if row.venue == "H")
        assert home.corners is None and home.cards is None
    engine.dispose()


def test_worker_ignores_nonpositive_provider_fixture_ids():
    engine = _setup()
    api = FakeStatsApi([{
        101: {"xg": 1.2}, 202: {"xg": 0.6},
    }])
    with Session(engine) as db:
        home = db.scalar(select(Team).where(Team.api_id == 101))
        away = db.scalar(select(Team).where(Team.api_id == 202))
        db.add(Match(
            sport="SOC", league="epl", ext_id="af-zero",
            fixture_id=0, home_id=home.id, away_id=away.id,
            kickoff=KICKOFF + dt.timedelta(days=1), status="final",
            home_score=1, away_score=0,
        ))
        db.commit()
        result = sync_fixture_stats(db, league="epl", season=2025, api=api, at=KICKOFF)
        assert result["complete"] == 1
        assert api.calls == [9001]
        assert db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 0)) is None
    engine.dispose()



def test_worker_can_enrich_only_before_cutoff_and_prefers_recent_fixtures():
    engine = _setup()
    api = FakeStatsApi([
        {101: {"xg": 1.4}, 202: {"xg": 0.8}},
    ])
    with Session(engine) as db:
        home = db.scalar(select(Team).where(Team.api_id == 101))
        away = db.scalar(select(Team).where(Team.api_id == 202))
        db.add_all([
            Match(
                sport="SOC", league="epl", ext_id="af-9002",
                fixture_id=9002, home_id=home.id, away_id=away.id,
                kickoff=KICKOFF + dt.timedelta(days=1), status="final",
                home_score=1, away_score=0,
            ),
            Match(
                sport="SOC", league="epl", ext_id="af-9003",
                fixture_id=9003, home_id=home.id, away_id=away.id,
                kickoff=KICKOFF + dt.timedelta(days=3), status="final",
                home_score=2, away_score=0,
            ),
        ])
        db.commit()
        result = sync_fixture_stats(
            db, league="epl", season=2025, max_fixtures=1, api=api,
            at=KICKOFF, before=KICKOFF + dt.timedelta(days=2),
        )
        assert result["complete"] == 1
        assert api.calls == [9002]
        db.commit()
        assert db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9002))
        assert db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9003)) is None
    engine.dispose()



def test_worker_can_limit_history_enrichment_to_target_teams():
    engine = _setup()
    api = FakeStatsApi([
        {101: {"xg": 1.4}, 202: {"xg": 0.8}},
    ])
    with Session(engine) as db:
        target_home = db.scalar(select(Team).where(Team.api_id == 101))
        target_away = db.scalar(select(Team).where(Team.api_id == 202))
        unrelated_home = Team(sport="SOC", name="Unrelated Home", short="UH", api_id=303)
        unrelated_away = Team(sport="SOC", name="Unrelated Away", short="UA", api_id=404)
        db.add_all([unrelated_home, unrelated_away])
        db.flush()
        db.add(Match(
            sport="SOC", league="epl", ext_id="af-9010",
            fixture_id=9010, home_id=unrelated_home.id, away_id=unrelated_away.id,
            kickoff=KICKOFF + dt.timedelta(days=1), status="final",
            home_score=1, away_score=0,
        ))
        db.commit()

        result = sync_fixture_stats(
            db, league="epl", season=2025, max_fixtures=10, api=api,
            at=KICKOFF, before=KICKOFF + dt.timedelta(days=2),
            team_ids=(target_home.id, target_away.id),
        )
        assert result["complete"] == 1
        assert api.calls == [9001]
        assert db.scalar(select(FixtureStatsSync).where(FixtureStatsSync.fixture_id == 9010)) is None
    engine.dispose()


def test_worker_rejects_invalid_target_team_ids():
    import pytest

    engine = _setup()
    with Session(engine) as db:
        for invalid in ((), (1, 1), (0,), (True,), "1"):
            with pytest.raises(ValueError, match="team_ids"):
                sync_fixture_stats(
                    db, league="epl", season=2025, api=FakeStatsApi([]),
                    team_ids=invalid,
                )
    engine.dispose()
