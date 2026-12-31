"""Offline tests for the transactional append-only odds writer."""
import datetime as dt
import unittest

import tests._shims  # noqa: F401,E402

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db import Base
from app.models import OddsMarketSnapshot, PersistedOddsObservation
from app.providers.odds.observation_views import ExecutableMarket
from app.providers.odds.persistence import (
    OddsPersistenceError,
    OddsSnapshotConflict,
    persist_executable_market,
)

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


class OddsWriterTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(
            self.engine,
            tables=[OddsMarketSnapshot.__table__, PersistedOddsObservation.__table__],
        )

    def tearDown(self):
        self.engine.dispose()

    def market(self, *, book="book-a", payload="a" * 64, outcomes=None):
        return ExecutableMarket(
            provider="test-provider",
            provider_event_id="event-1",
            bookmaker_key=book,
            bookmaker_title=book,
            market_key="h2h",
            period="provider_default",
            observed_at=NOW,
            received_at=NOW,
            raw_payload_hash=payload,
            normalizer_version="test-v1",
            outcomes=tuple(outcomes or (
                ("away", 3.2, None), ("draw", 3.1, None), ("home", 2.1, None),
            )),
        )

    def counts(self, session):
        return (
            session.scalar(select(func.count()).select_from(OddsMarketSnapshot)),
            session.scalar(select(func.count()).select_from(PersistedOddsObservation)),
        )

    def test_persists_parent_and_all_children_atomically(self):
        with Session(self.engine) as session:
            snapshot, created = persist_executable_market(session, self.market())
            self.assertTrue(created)
            self.assertEqual(self.counts(session), (1, 3))
            session.commit()
            self.assertEqual(self.counts(session), (1, 3))

    def test_repeated_identical_payload_is_idempotent(self):
        with Session(self.engine) as session:
            first, created_first = persist_executable_market(session, self.market())
            session.commit()
            second, created_second = persist_executable_market(session, self.market())
            session.commit()
            self.assertTrue(created_first)
            self.assertFalse(created_second)
            self.assertEqual(first.id, second.id)
            self.assertEqual(self.counts(session), (1, 3))

    def test_changed_payload_hash_creates_new_snapshot(self):
        with Session(self.engine) as session:
            persist_executable_market(session, self.market(payload="a" * 64))
            persist_executable_market(session, self.market(payload="b" * 64))
            session.commit()
            self.assertEqual(self.counts(session), (2, 6))

    def test_bookmakers_are_never_combined(self):
        with Session(self.engine) as session:
            persist_executable_market(session, self.market(book="book-a"))
            persist_executable_market(session, self.market(book="book-b"))
            session.commit()
            self.assertEqual(self.counts(session), (2, 6))

    def test_unknown_bookmaker_fails_closed_without_writing(self):
        market = self.market(book="")
        with Session(self.engine) as session:
            with self.assertRaises(OddsPersistenceError):
                persist_executable_market(session, market)
            self.assertEqual(self.counts(session), (0, 0))


    def test_non_string_payload_hash_fails_closed(self):
        market = self.market(payload=None)
        with Session(self.engine) as session:
            with self.assertRaises(OddsPersistenceError):
                persist_executable_market(session, market)
            self.assertEqual(self.counts(session), (0, 0))

    def test_duplicate_outcome_fails_before_parent_insert(self):
        market = self.market(outcomes=(
            ("home", 2.1, None), ("home", 2.2, None), ("away", 3.2, None),
        ))
        with Session(self.engine) as session:
            with self.assertRaises(OddsPersistenceError):
                persist_executable_market(session, market)
            self.assertEqual(self.counts(session), (0, 0))


    def test_child_insert_failure_rolls_back_snapshot_and_all_children(self):
        from sqlalchemy import text
        from sqlalchemy.exc import IntegrityError

        with Session(self.engine) as session:
            session.execute(text("""
                CREATE TRIGGER reject_test_child
                BEFORE INSERT ON odds_observations
                BEGIN
                    SELECT RAISE(ABORT, 'forced child insert failure');
                END
            """))
            session.commit()
            with self.assertRaises(IntegrityError):
                persist_executable_market(session, self.market())
            # The writer's SAVEPOINT must have removed the parent as well.
            self.assertEqual(self.counts(session), (0, 0))
            session.rollback()

    def test_existing_snapshot_with_different_observation_set_conflicts(self):
        with Session(self.engine) as session:
            persist_executable_market(session, self.market())
            session.commit()
            altered = self.market(outcomes=(
                ("away", 3.2, None), ("draw", 3.1, None), ("home", 2.2, None),
            ))
            with self.assertRaises(OddsSnapshotConflict):
                persist_executable_market(session, altered)
            self.assertEqual(self.counts(session), (1, 3))


    def test_received_at_is_not_part_of_snapshot_identity(self):
        later_received = NOW + dt.timedelta(minutes=5)
        first_market = self.market()
        second_market = self.market()
        second_market = ExecutableMarket(
            provider=second_market.provider,
            provider_event_id=second_market.provider_event_id,
            bookmaker_key=second_market.bookmaker_key,
            bookmaker_title=second_market.bookmaker_title,
            market_key=second_market.market_key,
            period=second_market.period,
            observed_at=second_market.observed_at,
            received_at=later_received,
            raw_payload_hash=second_market.raw_payload_hash,
            normalizer_version=second_market.normalizer_version,
            outcomes=second_market.outcomes,
        )
        with Session(self.engine) as session:
            first, created_first = persist_executable_market(session, first_market)
            session.commit()
            second, created_second = persist_executable_market(session, second_market)
            session.commit()
            self.assertTrue(created_first)
            self.assertFalse(created_second)
            self.assertEqual(first.id, second.id)
            self.assertEqual(second.received_at.replace(tzinfo=dt.timezone.utc), NOW)
            self.assertEqual(self.counts(session), (1, 3))


if __name__ == "__main__":
    unittest.main()
