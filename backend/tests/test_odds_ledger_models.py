"""Offline relational-contract tests for append-only odds ledger ORM models.

These tests exercise schema constraints only. Append-only UPDATE/DELETE enforcement
is intentionally covered by the Alembic trigger migration in the next gate.
"""
import datetime as dt
import hashlib
import unittest

import tests._shims  # noqa: F401,E402

from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base
from app.models import OddsMarketSnapshot, PersistedOddsObservation

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


class OddsLedgerOrmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(
            cls.engine,
            tables=[OddsMarketSnapshot.__table__, PersistedOddsObservation.__table__],
        )

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        with self.engine.begin() as conn:
            conn.execute(PersistedOddsObservation.__table__.delete())
            conn.execute(OddsMarketSnapshot.__table__.delete())

    def snapshot(self, *, book="book-a", payload="a" * 64, observed=NOW):
        return OddsMarketSnapshot(
            provider="test-provider",
            provider_event_id="event-1",
            bookmaker_key=book,
            bookmaker_title=book,
            market_key="h2h",
            period="provider_default",
            observed_at=observed,
            received_at=NOW,
            raw_payload_hash=payload,
            normalizer_version="test-v1",
        )

    def observation(self, snapshot_id, *, outcome="home", line=None, line_key="__NULL__", price="1.90", fingerprint=None):
        return PersistedOddsObservation(
            snapshot_id=snapshot_id,
            outcome_key=outcome,
            outcome_name=outcome.title(),
            line=line,
            line_key=line_key,
            odds_decimal=price,
            observation_fingerprint=fingerprint or hashlib.sha256((outcome + (line_key or "")).encode()).hexdigest(),
        )

    def test_snapshot_identity_is_idempotency_key(self):
        with Session(self.engine) as session:
            session.add(self.snapshot())
            session.commit()
        with Session(self.engine) as session:
            session.add(self.snapshot())
            with self.assertRaises(IntegrityError):
                session.commit()

    def test_changed_payload_hash_creates_new_snapshot(self):
        with Session(self.engine) as session:
            session.add_all([self.snapshot(payload="a" * 64), self.snapshot(payload="b" * 64)])
            session.commit()
            self.assertEqual(session.scalar(select(func.count()).select_from(OddsMarketSnapshot)), 2)

    def test_bookmakers_are_distinct_snapshot_identities(self):
        with Session(self.engine) as session:
            session.add_all([self.snapshot(book="book-a"), self.snapshot(book="book-b")])
            session.commit()
            self.assertEqual(session.scalar(select(func.count()).select_from(OddsMarketSnapshot)), 2)

    def test_null_line_uses_explicit_line_key_for_uniqueness(self):
        with Session(self.engine) as session:
            parent = self.snapshot()
            session.add(parent)
            session.flush()
            session.add(self.observation(parent.id, outcome="home", line=None, line_key="__NULL__"))
            session.commit()
        with Session(self.engine) as session:
            parent_id = session.scalar(select(OddsMarketSnapshot.id))
            session.add(self.observation(parent_id, outcome="home", line=None, line_key="__NULL__"))
            with self.assertRaises(IntegrityError):
                session.commit()

    def test_different_lines_can_coexist_for_same_outcome(self):
        with Session(self.engine) as session:
            parent = self.snapshot()
            session.add(parent)
            session.flush()
            session.add_all([
                self.observation(parent.id, outcome="over", line=2.5, line_key="2.5", fingerprint="1" * 64),
                self.observation(parent.id, outcome="over", line=3.5, line_key="3.5", fingerprint="2" * 64),
            ])
            session.commit()
            self.assertEqual(session.scalar(select(func.count()).select_from(PersistedOddsObservation)), 2)

    def test_invalid_decimal_price_rolls_back_parent_and_child_atomically(self):
        with Session(self.engine) as session:
            parent = self.snapshot()
            session.add(parent)
            session.flush()
            session.add(self.observation(parent.id, price="1.00"))
            with self.assertRaises(IntegrityError):
                session.commit()
            session.rollback()
        with Session(self.engine) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(OddsMarketSnapshot)), 0)
            self.assertEqual(session.scalar(select(func.count()).select_from(PersistedOddsObservation)), 0)


if __name__ == "__main__":
    unittest.main()
