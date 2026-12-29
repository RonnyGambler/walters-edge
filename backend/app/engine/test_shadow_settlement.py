import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.shadow_settlement import settle_soccer_shadow_predictions
from app.models import Match, ShadowPrediction, Team


UTC = dt.timezone.utc
KICKOFF = dt.datetime(2026, 12, 20, 18, tzinfo=UTC)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _prediction(db, *, sport="SOC", market="1x2", status="final",
                home_score=2, away_score=1, result=None):
    home = Team(sport=sport, name=f"Home-{sport}-{market}-{status}-{home_score}-{away_score}",
                short="H")
    away = Team(sport=sport, name=f"Away-{sport}-{market}-{status}-{home_score}-{away_score}",
                short="A")
    db.add_all([home, away])
    db.flush()
    match = Match(
        sport=sport, league="epl" if sport == "SOC" else "nba",
        ext_id=f"{sport}-{market}-{status}-{home.id}",
        home_id=home.id, away_id=away.id, kickoff=KICKOFF, status=status,
        home_score=home_score, away_score=away_score,
    )
    db.add(match)
    db.flush()
    row = ShadowPrediction(
        match_id=match.id, sport=sport, league=match.league, market=market,
        engine_version="test-v1", feature_cutoff=KICKOFF - dt.timedelta(hours=1),
        predicted_at=KICKOFF - dt.timedelta(minutes=30),
        prediction={"home_win": 0.5, "draw": 0.2, "away_win": 0.3},
        feature_snapshot={"test": True}, source_snapshot={"provider": "test"},
        result=result,
    )
    db.add(row)
    db.flush()
    return row, match


@pytest.mark.parametrize(
    "home,away,outcome",
    [(2, 1, "home_win"), (1, 2, "away_win"), (1, 1, "draw")],
)
def test_settles_final_soccer_1x2_with_exact_score(db, home, away, outcome):
    row, _ = _prediction(db, home_score=home, away_score=away)

    assert settle_soccer_shadow_predictions(db) == 1
    assert row.result == {
        "outcome": outcome, "home_score": home, "away_score": away,
        "settlement_method": "final_match_score",
    }
    assert row.settled_at is not None
    assert row.settled_at.tzinfo is not None


def test_pending_match_is_not_settled(db):
    row, _ = _prediction(db, status="scheduled")
    assert settle_soccer_shadow_predictions(db) == 0
    assert row.result is None
    assert row.settled_at is None


def test_final_match_cannot_be_settled_before_kickoff(db):
    row, match = _prediction(db)
    before_kickoff = KICKOFF - dt.timedelta(seconds=1)
    assert settle_soccer_shadow_predictions(db, now=before_kickoff) == 0
    assert row.result is None
    assert row.settled_at is None
    assert settle_soccer_shadow_predictions(db, now=KICKOFF) == 1
    assert row.settled_at.replace(tzinfo=UTC) == KICKOFF


def test_settlement_rejects_naive_clock(db):
    _prediction(db)
    with pytest.raises(ValueError, match="timezone-aware"):
        settle_soccer_shadow_predictions(db, now=dt.datetime(2026, 12, 29, 12))


def test_settlement_is_idempotent_and_does_not_overwrite(db):
    original = {"outcome": "away_win", "home_score": 0, "away_score": 1,
                "settlement_method": "manual_verified"}
    row, _ = _prediction(db, result=original)
    assert settle_soccer_shadow_predictions(db) == 0
    assert row.result == original
    assert row.settled_at is None


@pytest.mark.parametrize("home,away", [(-1, 2), (2, -1)])
def test_invalid_negative_scores_are_skipped(db, home, away):
    row, _ = _prediction(db, home_score=home, away_score=away)
    assert settle_soccer_shadow_predictions(db) == 0
    assert row.result is None


def test_only_soccer_1x2_predictions_are_settled(db):
    basketball, _ = _prediction(db, sport="NBA")
    totals, _ = _prediction(db, market="totals")
    assert settle_soccer_shadow_predictions(db) == 0
    assert basketball.result is None
    assert totals.result is None


@pytest.mark.parametrize("limit", [0, -1, True, 5001, 1.5])
def test_invalid_batch_limit_fails_closed(db, limit):
    with pytest.raises(ValueError, match="limit"):
        settle_soccer_shadow_predictions(db, limit=limit)
