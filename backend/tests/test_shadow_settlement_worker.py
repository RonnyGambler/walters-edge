"""Regression tests for immutable, stake-free SOC shadow settlement behavior."""
import datetime as dt

import pytest
import tests._shims  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.shadow_settlement import settle_soccer_shadow_predictions
from app.models import Match, ShadowPrediction, Team


UTC = dt.timezone.utc


def _utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine, Session(engine)


def _seed_shadow(db, *, status="final", kickoff=None, home_score=2, away_score=1):
    home = Team(sport="SOC", name="Home", short="H")
    away = Team(sport="SOC", name="Away", short="A")
    db.add_all([home, away])
    db.flush()
    kickoff = kickoff or dt.datetime(2026, 12, 29, 18, tzinfo=UTC)
    match = Match(
        sport="SOC", league="epl", ext_id="shadow-settlement-fixture",
        home_id=home.id, away_id=away.id, kickoff=kickoff, status=status,
        home_score=home_score, away_score=away_score,
    )
    db.add(match)
    db.flush()
    prediction = ShadowPrediction(
        match_id=match.id, sport="SOC", league="epl", market="1x2",
        engine_version="shadow-settlement-test-v1",
        feature_cutoff=kickoff - dt.timedelta(hours=2),
        predicted_at=kickoff - dt.timedelta(hours=1),
        prediction={"home_win": 0.6, "draw": 0.2, "away_win": 0.2},
        feature_snapshot={"test": True}, source_snapshot={"source": "synthetic"},
    )
    db.add(prediction)
    db.commit()
    return match, prediction


def test_shadow_settlement_is_idempotent_and_freezes_first_result():
    engine, db = _session()
    try:
        match, prediction = _seed_shadow(db)
        cutoff = dt.datetime(2026, 12, 30, 12, tzinfo=UTC)

        assert settle_soccer_shadow_predictions(db, now=cutoff) == 1
        db.commit()
        stored = db.scalar(select(ShadowPrediction).where(
            ShadowPrediction.id == prediction.id
        ))
        assert stored.result == {
            "outcome": "home_win",
            "home_score": 2,
            "away_score": 1,
            "settlement_method": "final_match_score",
        }
        assert _utc(stored.settled_at) == cutoff

        # A later correction to the current Match projection must not rewrite
        # the first shadow settlement.
        match.home_score = 1
        match.away_score = 2
        db.commit()
        assert settle_soccer_shadow_predictions(db, now=cutoff + dt.timedelta(days=1)) == 0
        db.commit()

        db.refresh(stored)
        assert stored.result["outcome"] == "home_win"
        assert (stored.result["home_score"], stored.result["away_score"]) == (2, 1)
        assert _utc(stored.settled_at) == cutoff
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize(
    "status,kickoff",
    [
        ("scheduled", dt.datetime(2026, 12, 29, 18, tzinfo=UTC)),
        ("live", dt.datetime(2026, 12, 29, 18, tzinfo=UTC)),
        ("final", dt.datetime(2026, 12, 31, 18, tzinfo=UTC)),
    ],
)
def test_shadow_settlement_skips_nonfinal_or_not_yet_kicked_off(status, kickoff):
    engine, db = _session()
    try:
        _seed_shadow(db, status=status, kickoff=kickoff)
        assert settle_soccer_shadow_predictions(
            db, now=dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
        ) == 0
    finally:
        db.close()
        engine.dispose()


def test_shadow_settlement_rejects_naive_cutoff():
    engine, db = _session()
    try:
        with pytest.raises(ValueError, match="timezone-aware"):
            settle_soccer_shadow_predictions(
                db, now=dt.datetime(2026, 12, 30, 12)
            )
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize("limit", [0, -1, 5001, True, 1.5, "1", None])
def test_shadow_settlement_rejects_invalid_batch_limit(limit):
    engine, db = _session()
    try:
        with pytest.raises(ValueError, match="limit"):
            settle_soccer_shadow_predictions(db, limit=limit)
    finally:
        db.close()
        engine.dispose()


def test_shadow_settlement_accepts_kickoff_exactly_at_cutoff():
    engine, db = _session()
    try:
        cutoff = dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
        _seed_shadow(db, kickoff=cutoff)
        assert settle_soccer_shadow_predictions(db, now=cutoff) == 1
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize(
    "home_score,away_score",
    [
        (-1, 0),
        (0, -1),
        (1.5, 0),
        (0, 1.5),
    ],
)
def test_shadow_settlement_skips_invalid_score_values(home_score, away_score):
    engine, db = _session()
    try:
        _seed_shadow(db, home_score=home_score, away_score=away_score)
        assert settle_soccer_shadow_predictions(
            db, now=dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
        ) == 0
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize(
    "sport,market",
    [
        ("NBA", "1x2"),
        ("SOC", "spread"),
        ("SOC", "total"),
    ],
)
def test_shadow_settlement_only_processes_soccer_1x2(sport, market):
    engine, db = _session()
    try:
        _match, prediction = _seed_shadow(db)
        prediction.sport = sport
        prediction.market = market
        db.commit()
        assert settle_soccer_shadow_predictions(
            db, now=dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
        ) == 0
        db.refresh(prediction)
        assert prediction.result is None
        assert prediction.settled_at is None
    finally:
        db.close()
        engine.dispose()



def test_shadow_settlement_uses_persisted_integer_score_representation():
    engine, db = _session()
    try:
        match, _prediction = _seed_shadow(db, home_score=True, away_score=False)
        db.refresh(match)
        # SQL integer columns normalize bool inputs to 1/0 on persistence.
        assert match.home_score == 1
        assert match.away_score == 0
        assert type(match.home_score) is int
        assert type(match.away_score) is int
        assert settle_soccer_shadow_predictions(
            db, now=dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
        ) == 1
    finally:
        db.close()
        engine.dispose()



def test_shadow_settlement_skips_soccer_prediction_linked_to_non_soccer_match():
    engine, db = _session()
    try:
        match, prediction = _seed_shadow(db)
        match.sport = "NBA"
        db.commit()
        assert prediction.sport == "SOC"
        assert settle_soccer_shadow_predictions(
            db, now=dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
        ) == 0
        db.refresh(prediction)
        assert prediction.result is None
    finally:
        db.close()
        engine.dispose()
