"""Regression tests for legacy session_scope and pipeline commit boundaries.

No external provider, scheduler, shared database, or network is used.
"""
import tests._shims  # noqa: F401

import datetime as dt

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import db as db_module
from app import pipeline
from app.db import Base
from app.models import Match, Team


@pytest.fixture
def sqlite_session_factory(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    def make_session():
        return Session(engine, expire_on_commit=False)

    monkeypatch.setattr(db_module, "SessionLocal", make_session)
    try:
        yield engine
    finally:
        engine.dispose()


def test_session_scope_commits_on_normal_exit(sqlite_session_factory):
    with db_module.session_scope() as db:
        db.add(Team(sport="SOC", name="Committed Club", short="Committed"))

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(select(Team).where(Team.name == "Committed Club")) is not None


def test_session_scope_rolls_back_when_exception_escapes(sqlite_session_factory):
    with pytest.raises(RuntimeError, match="abort caller transaction"):
        with db_module.session_scope() as db:
            db.add(Team(sport="SOC", name="Rolled Back Club", short="Rolled Back"))
            raise RuntimeError("abort caller transaction")

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(select(Team).where(Team.name == "Rolled Back Club")) is None


def test_explicit_inner_commit_survives_later_session_scope_rollback(sqlite_session_factory):
    with pytest.raises(RuntimeError, match="failure after internal commit"):
        with db_module.session_scope() as db:
            db.add(Team(sport="SOC", name="Inner Commit Club", short="Inner Commit"))
            db.commit()
            raise RuntimeError("failure after internal commit")

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(select(Team).where(Team.name == "Inner Commit Club")) is not None


class FakeApiFootball:
    def __init__(self, *, fail_link=False, source_gate=None):
        self.fail_link = fail_link

    def fixtures_between(self, league, start, end):
        if league != "epl":
            return []
        return [{
            "fixture_id": 99001,
            "date": dt.datetime(2027, 1, 3, 15, tzinfo=dt.timezone.utc),
            "home": "Lifecycle Home",
            "away": "Lifecycle Away",
            "home_api_id": 9101,
            "away_api_id": 9102,
            "city": "London",
            "status": "NS",
            "home_goals": None,
            "away_goals": None,
        }]


def test_attach_fixtures_internal_commit_survives_outer_task_failure(
    sqlite_session_factory, monkeypatch
):
    monkeypatch.setattr(pipeline, "ApiFootball", lambda source_gate=None: FakeApiFootball(source_gate=source_gate))
    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)

    with pytest.raises(RuntimeError, match="failure after attach_fixtures"):
        with db_module.session_scope() as db:
            pipeline.attach_fixtures(db)
            raise RuntimeError("failure after attach_fixtures")

    with Session(sqlite_session_factory) as verify:
        home = verify.scalar(select(Team).where(Team.name == "Lifecycle Home"))
        away = verify.scalar(select(Team).where(Team.name == "Lifecycle Away"))
        assert home is not None and home.api_id == 9101
        assert away is not None and away.api_id == 9102


def test_attach_fixtures_failure_before_internal_commit_is_rolled_back(
    sqlite_session_factory, monkeypatch
):
    monkeypatch.setattr(pipeline, "ApiFootball", lambda source_gate=None: FakeApiFootball(source_gate=source_gate))
    monkeypatch.setattr(
        pipeline,
        "_link_api_team",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("link failure")),
    )

    with pytest.raises(RuntimeError, match="link failure"):
        with db_module.session_scope() as db:
            pipeline.attach_fixtures(db)

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(select(Team).where(Team.name == "Lifecycle Home")) is None
        assert verify.scalar(select(Team).where(Team.name == "Lifecycle Away")) is None


class FakeOddsApi:
    def __init__(self, source_gate=None):
        pass

    def scores(self, league):
        return []


class FakeResultsApiFootball:
    def __init__(self, source_gate=None):
        pass

    def fixtures_between(self, league, start, end):
        if league != "epl":
            return []
        return [{
            "fixture_id": 99002,
            "date": dt.datetime(2027, 1, 2, 15, tzinfo=dt.timezone.utc),
            "status": "FT",
            "home": "Results Home",
            "away": "Results Away",
            "home_api_id": 9201,
            "away_api_id": 9202,
            "home_goals": 2,
            "away_goals": 1,
            "city": "London",
        }]


def test_ingest_results_internal_commit_survives_outer_task_failure(
    sqlite_session_factory, monkeypatch
):
    monkeypatch.setattr(pipeline, "OddsApi", FakeOddsApi)
    monkeypatch.setattr(pipeline, "ApiFootball", FakeResultsApiFootball)
    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)

    with pytest.raises(RuntimeError, match="failure after ingest_results"):
        with db_module.session_scope() as db:
            pipeline.ingest_results(db)
            raise RuntimeError("failure after ingest_results")

    with Session(sqlite_session_factory) as verify:
        match = verify.scalar(select(Match).where(Match.ext_id == "af-99002"))
        assert match is not None
        home = verify.get(Team, match.home_id)
        away = verify.get(Team, match.away_id)
        assert home.api_id == 9201
        assert away.api_id == 9202


def test_ingest_results_failure_before_internal_commit_is_rolled_back(
    sqlite_session_factory, monkeypatch
):
    monkeypatch.setattr(pipeline, "OddsApi", FakeOddsApi)
    monkeypatch.setattr(pipeline, "ApiFootball", FakeResultsApiFootball)
    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        pipeline,
        "_link_api_team",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("results link failure")),
    )

    with pytest.raises(RuntimeError, match="results link failure"):
        with db_module.session_scope() as db:
            pipeline.ingest_results(db)

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(select(Match).where(Match.ext_id == "af-99002")) is None
        assert verify.scalar(select(Team).where(Team.name == "Results Home")) is None
        assert verify.scalar(select(Team).where(Team.name == "Results Away")) is None


def test_bootstrap_task_rolls_back_results_when_ratings_stage_fails(
    sqlite_session_factory, monkeypatch
):
    from app import tasks

    monkeypatch.setattr(pipeline, "OddsApi", FakeOddsApi)
    monkeypatch.setattr(pipeline, "ApiFootball", FakeResultsApiFootball)
    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        pipeline,
        "recompute_ratings",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("ratings stage failed")),
    )
    task_failures = []
    monkeypatch.setattr(
        tasks.cache,
        "mark_source",
        lambda name, ok, detail=None: task_failures.append((name, ok, detail)),
    )

    # _guard absorbs task exceptions; the enclosing session rolls back the
    # uncommitted result batch when the next stage fails.
    tasks.bootstrap()

    with Session(sqlite_session_factory) as verify:
        match = verify.scalar(select(Match).where(Match.ext_id == "af-99002"))
        assert match is None
        assert verify.scalar(select(Team).where(Team.name == "Results Home")) is None
        assert verify.scalar(select(Team).where(Team.name == "Results Away")) is None
    assert any(name == "task:bootstrap" and ok is False for name, ok, _ in task_failures)


def test_prematch_task_rolls_back_odds_and_fixtures_when_stats_stage_fails(
    sqlite_session_factory, monkeypatch
):
    from app import tasks

    monkeypatch.setattr(pipeline, "ApiFootball", lambda source_gate=None: FakeApiFootball(source_gate=source_gate))
    monkeypatch.setattr(pipeline, "ingest_odds", lambda *args, **kwargs: 0)
    monkeypatch.setattr(pipeline, "upcoming_matches", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        pipeline,
        "refresh_team_stats",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("team stats stage failed")),
    )
    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)
    task_failures = []
    monkeypatch.setattr(
        tasks.cache,
        "mark_source",
        lambda name, ok, detail=None: task_failures.append((name, ok, detail)),
    )

    # Both ingestion stages defer to the task's session; stats failure rolls them back.
    tasks.refresh_prematch_odds()

    with Session(sqlite_session_factory) as verify:
        home = verify.scalar(select(Team).where(Team.name == "Lifecycle Home"))
        away = verify.scalar(select(Team).where(Team.name == "Lifecycle Away"))
        assert home is None
        assert away is None
    assert any(name == "task:prematch_odds" and ok is False for name, ok, _ in task_failures)


def test_daily_ratings_task_rolls_back_results_when_settlement_fails(
    sqlite_session_factory, monkeypatch
):
    from app import tasks

    monkeypatch.setattr(pipeline, "OddsApi", FakeOddsApi)
    monkeypatch.setattr(pipeline, "ApiFootball", FakeResultsApiFootball)
    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        pipeline,
        "settle_predictions",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("settlement stage failed")),
    )
    task_failures = []
    monkeypatch.setattr(
        tasks.cache,
        "mark_source",
        lambda name, ok, detail=None: task_failures.append((name, ok, detail)),
    )

    # Result ingestion defers its commit; failed settlement aborts the task transaction.
    tasks.recalculate_ratings_and_top5()

    with Session(sqlite_session_factory) as verify:
        match = verify.scalar(select(Match).where(Match.ext_id == "af-99002"))
        assert match is None
    assert any(name == "task:ratings_top5" and ok is False for name, ok, _ in task_failures)

def test_ingest_odds_deferred_commit_rolls_back_with_caller(
    sqlite_session_factory, monkeypatch
):
    from types import SimpleNamespace

    def fake_registry_call(name, *, league, hours):
        assert name == "odds"
        rows = []
        if league == "nba":
            rows = [{
                "ext_id": "odds-deferred-001",
                "home": "Deferred Home",
                "away": "Deferred Away",
                "kickoff": dt.datetime(2027, 1, 4, 1, tzinfo=dt.timezone.utc),
                "markets": {
                    "h2h": {"price_home": 1.9, "price_away": 1.9},
                },
            }]
        return SimpleNamespace(data=rows, provider="fake", cached=False, stale_seconds=0)

    monkeypatch.setattr(pipeline.registry, "call", fake_registry_call)
    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)

    with pytest.raises(RuntimeError, match="abort deferred odds transaction"):
        with db_module.session_scope() as db:
            assert pipeline.ingest_odds(db, hours=72, commit=False) == 1
            raise RuntimeError("abort deferred odds transaction")

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(select(Match).where(Match.ext_id == "odds-deferred-001")) is None
        assert verify.scalar(select(Team).where(Team.name == "Deferred Home")) is None
        assert verify.scalar(select(Team).where(Team.name == "Deferred Away")) is None


@pytest.mark.parametrize("stage", ["weather", "injuries", "news"])
def test_refresh_stages_deferred_commit_rolls_back_with_caller(
    sqlite_session_factory, monkeypatch, stage
):
    from types import SimpleNamespace

    if stage == "weather":
        monkeypatch.setattr(pipeline, "OpenMeteo", lambda source_gate=None: object())
        refresh = lambda db, commit: pipeline.refresh_weather(db, [], commit=commit)
    elif stage == "injuries":
        monkeypatch.setattr(
            pipeline.registry,
            "call",
            lambda *args, **kwargs: SimpleNamespace(
                data=[], provider="fake", cached=False, stale_seconds=0
            ),
        )
        refresh = lambda db, commit: pipeline.refresh_injuries(db, commit=commit)
    else:
        refresh = lambda db, commit: pipeline.refresh_news(db, [], commit=commit)

    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline.cache, "set_json", lambda *args, **kwargs: None)

    with pytest.raises(RuntimeError, match="abort deferred refresh transaction"):
        with db_module.session_scope() as db:
            db.add(Team(sport="SOC", name=f"Deferred {stage}", short=f"Deferred {stage}"))
            refresh(db, False)
            raise RuntimeError("abort deferred refresh transaction")

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(
            select(Team).where(Team.name == f"Deferred {stage}")
        ) is None


@pytest.mark.parametrize("stage", ["weather", "injuries", "news"])
def test_refresh_stages_default_commit_remains_legacy_compatible(
    sqlite_session_factory, monkeypatch, stage
):
    from types import SimpleNamespace

    if stage == "weather":
        monkeypatch.setattr(pipeline, "OpenMeteo", lambda source_gate=None: object())
        refresh = lambda db: pipeline.refresh_weather(db, [])
    elif stage == "injuries":
        monkeypatch.setattr(
            pipeline.registry,
            "call",
            lambda *args, **kwargs: SimpleNamespace(
                data=[], provider="fake", cached=False, stale_seconds=0
            ),
        )
        refresh = lambda db: pipeline.refresh_injuries(db)
    else:
        refresh = lambda db: pipeline.refresh_news(db, [])

    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline.cache, "set_json", lambda *args, **kwargs: None)

    with pytest.raises(RuntimeError, match="failure after legacy refresh commit"):
        with db_module.session_scope() as db:
            db.add(Team(sport="SOC", name=f"Legacy {stage}", short=f"Legacy {stage}"))
            refresh(db)
            raise RuntimeError("failure after legacy refresh commit")

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(
            select(Team).where(Team.name == f"Legacy {stage}")
        ) is not None


@pytest.mark.parametrize("task_name,stage_name", [
    ("refresh_weather", "weather"),
    ("refresh_injuries", "injuries"),
    ("refresh_news", "news"),
])
def test_refresh_tasks_defer_stage_commit_until_decision_succeeds(
    sqlite_session_factory, monkeypatch, task_name, stage_name
):
    from app import tasks

    monkeypatch.setattr(tasks, "init_db", lambda: None)
    monkeypatch.setattr(tasks.cache, "mark_source", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        tasks,
        "_decide",
        lambda db: (_ for _ in ()).throw(RuntimeError("decision stage failed")),
    )

    def fake_stage(db, *args, **kwargs):
        assert kwargs.get("commit") is False
        db.add(Team(sport="SOC", name=f"Task {stage_name}", short=f"Task {stage_name}"))

    if stage_name == "weather":
        monkeypatch.setattr(pipeline, "refresh_weather", fake_stage)
    elif stage_name == "injuries":
        monkeypatch.setattr(pipeline, "refresh_injuries", fake_stage)
    else:
        monkeypatch.setattr(pipeline, "refresh_news", fake_stage)
    monkeypatch.setattr(pipeline, "upcoming_matches", lambda *args, **kwargs: [])

    getattr(tasks, task_name)()

    with Session(sqlite_session_factory) as verify:
        assert verify.scalar(
            select(Team).where(Team.name == f"Task {stage_name}")
        ) is None
