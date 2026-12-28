import datetime as dt

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.historical_backfill import (
    reconcile_fixture_backfill, restart_fixture_reconciliation, sync_next_fixture_page,
)
from app.models import HistoricalSyncState, Match


UTC = dt.timezone.utc
START = dt.date(2025, 8, 1)
END = dt.date(2026, 5, 31)


def _fixture(fid, *, status="FT", home_goals=2, away_goals=1):
    return {
        "fixture_id": fid,
        "date": dt.datetime(2025, 8, fid, 15, tzinfo=UTC),
        "status": status,
        "home": f"Home {fid}",
        "home_api_id": 1000 + fid,
        "away": f"Away {fid}",
        "away_api_id": 2000 + fid,
        "home_goals": home_goals,
        "away_goals": away_goals,
    }


class FakeApi:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def iter_fixture_pages(self, league, start_date, end_date, *, season, start_page, expected_total_pages):
        self.calls.append((start_page, expected_total_pages))
        total = len(self.pages)
        assert expected_total_pages in (None, total)
        for page in range(start_page, total + 1):
            yield page, total, self.pages[page - 1]


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_backfill_saves_each_page_and_cursor_in_same_transaction():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(2)]])
    with Session(engine) as db:
        first = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert first["status"] == "partial"
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.cursor == "page:2;total:2"
        assert db.scalar(select(Match).where(Match.fixture_id == 1)) is not None

        second = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert second["status"] == "awaiting_reconciliation"
        db.commit()
        assert api.calls == [(1, None), (2, 2)]
        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result == {"status": "complete", "complete": True, "fetched": 2, "stored": 2}
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.status == "complete"
        assert state.cursor == "complete:2"
    engine.dispose()


def test_backfill_rollback_retries_same_page_without_duplicate_rows():
    engine = _db()
    api = FakeApi([[_fixture(1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.rollback()
        assert db.scalar(select(Match)) is None
        retry = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert retry["page"] == 1
        db.commit()
        assert len(db.scalars(select(Match)).all()) == 1
    engine.dispose()


def test_incomplete_provider_response_does_not_erase_final_score():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(1, status="NS", home_goals=None, away_goals=None)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        assert (match.status, match.home_score, match.away_score) == ("final", 2, 1)
        # A new sync scope is not simulated here: directly test the normalizer on the same fixture.
        from app.engine.historical_backfill import _upsert_fixture
        outcome = _upsert_fixture(db, "epl", _fixture(1, status="NS", home_goals=None, away_goals=None))
        assert outcome in {"updated", "skipped"}
        assert (match.status, match.home_score, match.away_score) == ("final", 2, 1)
    engine.dispose()


def test_reconciliation_refuses_missing_stored_fixture():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(2)]])
    with Session(engine) as db:
        sync_next_fixture_page(db, league="epl", start_date=START, end_date=END, season=2025, api=api)
        db.commit()
        sync_next_fixture_page(db, league="epl", start_date=START, end_date=END, season=2025, api=api)
        db.commit()
        # Simulate an incomplete local write without changing the pinned provider window.
        db.execute(delete(Match).where(Match.fixture_id == 2))
        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result["complete"] is False
        assert result["status"] == "partial"
    engine.dispose()


def test_new_date_window_gets_independent_cursor_without_mutating_existing_window():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(2)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        first_state = db.scalar(select(HistoricalSyncState))
        first_cursor = first_state.cursor
        result = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=dt.date(2026, 5, 30),
            season=2025, api=api,
        )
        assert result["page"] == 1
        db.commit()
        states = db.scalars(select(HistoricalSyncState).order_by(HistoricalSyncState.id)).all()
        assert len(states) == 2
        assert states[0].cursor == first_cursor
        assert states[1].cursor == "page:2;total:2"
    engine.dispose()


def test_empty_provider_history_cannot_be_marked_complete():
    engine = _db()
    api = FakeApi([[]])
    with Session(engine) as db:
        result = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert result["status"] == "awaiting_reconciliation"
        db.commit()
        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result == {"status": "partial", "complete": False, "fetched": 0, "stored": 0}
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.status == "partial"
        assert state.last_success_at is None
    engine.dispose()


def test_reconciliation_rejects_changed_date_window():
    engine = _db()
    api = FakeApi([[_fixture(1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        try:
            reconcile_fixture_backfill(
                db, league="epl", start_date=START, end_date=dt.date(2026, 5, 30),
                season=2025,
            )
        except ValueError as exc:
            assert "fixture pages have not all been processed" in str(exc)
        else:
            raise AssertionError("reconciliation with a different date window must fail")
    engine.dispose()



def test_team_name_match_with_conflicting_provider_id_is_rejected():
    import pytest
    from app.engine.historical_backfill import _team
    from app.models import Team

    engine = _db()
    with Session(engine) as db:
        existing = Team(sport="SOC", name="Arsenal", short="ARS", api_id=42)
        db.add(existing)
        db.commit()

        with pytest.raises(ValueError, match="team identity conflict"):
            _team(db, "Arsenal", 99)

        assert db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == 42)).id == existing.id
        assert db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == 99)) is None
    engine.dispose()


def test_verified_score_correction_is_audited_once():
    from app.engine.historical_backfill import _upsert_fixture
    from app.models import HistoricalCorrection

    engine = _db()
    with Session(engine) as db:
        _upsert_fixture(db, "epl", _fixture(1, home_goals=2, away_goals=1))
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        assert (match.status, match.home_score, match.away_score) == ("final", 2, 1)

        outcome = _upsert_fixture(
            db, "epl", _fixture(1, home_goals=3, away_goals=1)
        )
        assert outcome == "updated"
        db.commit()
        audits = db.scalars(select(HistoricalCorrection)).all()
        assert len(audits) == 1
        assert audits[0].match_id == match.id
        assert audits[0].provider == "api_football"
        assert audits[0].provider_fixture_id == "1"
        assert audits[0].field_name == "final_score"
        assert audits[0].previous_value == {"home_score": 2, "away_score": 1}
        assert audits[0].corrected_value == {"home_score": 3, "away_score": 1}

        # Reprocessing the same corrected provider record must not create another event.
        _upsert_fixture(db, "epl", _fixture(1, home_goals=3, away_goals=1))
        db.commit()
        assert len(db.scalars(select(HistoricalCorrection)).all()) == 1
        assert (match.home_score, match.away_score) == (3, 1)
    engine.dispose()


def test_completed_window_can_be_reopened_for_bounded_score_corrections():
    from app.models import HistoricalCorrection

    engine = _db()
    api = FakeApi([[_fixture(1, home_goals=2, away_goals=1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()
        reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        db.commit()

        reopened = restart_fixture_reconciliation(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert reopened == {"status": "reopened", "cursor": "page:1", "provider_calls": 0}
        db.commit()

        correction_api = FakeApi([[_fixture(1, home_goals=3, away_goals=1)]])
        page = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025,
            api=correction_api,
        )
        assert page["updated"] == 1
        db.commit()
        match = db.scalar(select(Match).where(Match.fixture_id == 1))
        assert (match.home_score, match.away_score) == (3, 1)
        audits = db.scalars(select(HistoricalCorrection)).all()
        assert len(audits) == 1
        assert audits[0].previous_value == {"home_score": 2, "away_score": 1}
        assert audits[0].corrected_value == {"home_score": 3, "away_score": 1}

        completed = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert completed["complete"] is True
        assert completed["fetched"] == completed["stored"] == 1
        db.commit()
    engine.dispose()


def test_only_completed_fixture_windows_can_be_reopened():
    import pytest

    engine = _db()
    with Session(engine) as db:
        with pytest.raises(ValueError, match="only a completed fixture window"):
            restart_fixture_reconciliation(
                db, league="epl", start_date=START, end_date=END, season=2025
            )
    engine.dispose()


def test_duplicate_fixture_ids_in_provider_page_are_rejected_before_upserts():
    import pytest

    engine = _db()
    duplicate_page = [_fixture(1), _fixture(1, home_goals=4, away_goals=0)]
    with Session(engine) as db:
        with pytest.raises(ValueError, match="duplicate fixture IDs"):
            sync_next_fixture_page(
                db, league="epl", start_date=START, end_date=END,
                season=2025, api=FakeApi([duplicate_page]),
            )
        db.rollback()
        assert db.scalar(select(Match).where(Match.fixture_id == 1)) is None
    engine.dispose()

    
def test_reconciliation_ignores_fixture_ids_owned_by_another_provider():
    from app.models import Team

    engine = _db()
    api = FakeApi([[_fixture(1)]])
    with Session(engine) as db:
        sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        db.commit()

        home = Team(sport="SOC", name="Other Home", short="OH")
        away = Team(sport="SOC", name="Other Away", short="OA")
        db.add_all([home, away])
        db.flush()
        db.add(Match(
            sport="SOC", league="epl", ext_id="other-provider-999",
            fixture_id=999, home_id=home.id, away_id=away.id,
            kickoff=dt.datetime(2025, 8, 3, 15, tzinfo=UTC),
        ))
        db.commit()

        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result == {"status": "complete", "complete": True, "fetched": 1, "stored": 1}
    engine.dispose()


def test_duplicate_fixture_across_provider_pages_cannot_be_certified_complete():
    engine = _db()
    api = FakeApi([[_fixture(1)], [_fixture(1, home_goals=3, away_goals=0)]])
    with Session(engine) as db:
        first = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert first["status"] == "partial"
        db.commit()

        second = sync_next_fixture_page(
            db, league="epl", start_date=START, end_date=END, season=2025, api=api
        )
        assert second["status"] == "awaiting_reconciliation"
        db.commit()

        result = reconcile_fixture_backfill(
            db, league="epl", start_date=START, end_date=END, season=2025
        )
        assert result == {"status": "partial", "complete": False, "fetched": 2, "stored": 1}
        db.commit()
        state = db.scalar(select(HistoricalSyncState))
        assert state.status == "partial"
        assert "coverage mismatch" in state.error
    engine.dispose()
