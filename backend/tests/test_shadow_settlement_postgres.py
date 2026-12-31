"""PostgreSQL integration coverage for shadow settlement row-lock behavior."""
import datetime as dt
import uuid

import pytest
import tests._shims  # noqa: F401
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import engine
from app.engine.shadow_settlement import settle_soccer_shadow_predictions
from app.models import Match, ShadowPrediction, Team


if engine.dialect.name != "postgresql":
    pytest.skip("requires PostgreSQL", allow_module_level=True)


UTC = dt.timezone.utc


def test_shadow_settlement_skips_locked_prediction_and_retries_after_release():
    suffix = uuid.uuid4().hex
    cutoff = dt.datetime(2026, 12, 31, 12, tzinfo=UTC)
    home_id = away_id = match_id = prediction_id = None

    try:
        with Session(engine) as seed:
            home = Team(sport="SOC", name=f"Lock Home {suffix}", short="LH")
            away = Team(sport="SOC", name=f"Lock Away {suffix}", short="LA")
            seed.add_all([home, away])
            seed.flush()
            match = Match(
                sport="SOC",
                league="epl",
                ext_id=f"shadow-lock-{suffix}",
                home_id=home.id,
                away_id=away.id,
                kickoff=cutoff - dt.timedelta(days=1),
                status="final",
                home_score=2,
                away_score=1,
            )
            seed.add(match)
            seed.flush()
            prediction = ShadowPrediction(
                match_id=match.id,
                sport="SOC",
                league="epl",
                market="1x2",
                engine_version="shadow-lock-test-v1",
                feature_cutoff=match.kickoff - dt.timedelta(hours=2),
                predicted_at=match.kickoff - dt.timedelta(hours=1),
                prediction={"home_win": 0.6, "draw": 0.2, "away_win": 0.2},
                feature_snapshot={"test": True},
                source_snapshot={"source": "synthetic"},
            )
            seed.add(prediction)
            seed.commit()
            home_id, away_id, match_id, prediction_id = (
                home.id, away.id, match.id, prediction.id
            )

        # Hold the candidate row lock in one transaction. The worker's
        # FOR UPDATE SKIP LOCKED query must not block or settle this row.
        with engine.connect() as locker:
            lock_tx = locker.begin()
            locker.execute(
                select(ShadowPrediction.id)
                .where(ShadowPrediction.id == prediction_id)
                .with_for_update()
            )
            with Session(engine) as worker:
                assert settle_soccer_shadow_predictions(worker, now=cutoff) == 0
                worker.commit()
            lock_tx.commit()

        # Once the lock is released, a later worker can settle the same row.
        with Session(engine) as worker:
            assert settle_soccer_shadow_predictions(worker, now=cutoff) == 1
            worker.commit()
            stored = worker.get(ShadowPrediction, prediction_id)
            assert stored.result["outcome"] == "home_win"
            assert stored.result["home_score"] == 2
            assert stored.result["away_score"] == 1
    finally:
        # Test-only cleanup. The integration database is disposable CI state.
        with Session(engine) as cleanup:
            if prediction_id is not None:
                row = cleanup.get(ShadowPrediction, prediction_id)
                if row is not None:
                    cleanup.delete(row)
            if match_id is not None:
                row = cleanup.get(Match, match_id)
                if row is not None:
                    cleanup.delete(row)
            if home_id is not None:
                row = cleanup.get(Team, home_id)
                if row is not None:
                    cleanup.delete(row)
            if away_id is not None:
                row = cleanup.get(Team, away_id)
                if row is not None:
                    cleanup.delete(row)
            cleanup.commit()
