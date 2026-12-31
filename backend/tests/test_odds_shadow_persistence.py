"""Tests for the isolated, default-off odds shadow adapter."""
import datetime as dt

import tests._shims  # noqa: F401,E402

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.db import Base
from app.models import OddsMarketSnapshot, PersistedOddsObservation
from app.providers.base import NormalizedMatch, OddsObservation
from app.providers.odds.shadow_persistence import persist_normalized_match_shadow

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


def row(book, outcome, price, *, line=None, observed=NOW, received=NOW):
    return OddsObservation(
        provider="test-provider", provider_event_id="event-1",
        bookmaker_key=book, bookmaker_title=book, market_key="h2h",
        period="provider_default", outcome_key=outcome, outcome_name=outcome.title(),
        line=line, odds_decimal=price, observed_at=observed, received_at=received,
        raw_payload_hash=("a" if book == "book-a" else "b") * 64,
        normalizer_version="test-v1",
    )


def match(observations):
    return NormalizedMatch(
        ext_id="event-1", league="epl", home="Home", away="Away",
        kickoff=NOW + dt.timedelta(hours=2),
        markets={"h2h": {"price_home": 2.1, "price_draw": 3.1, "price_away": 3.2}},
        source="test", fetched_at=NOW, observations=list(observations),
    )


class OddsShadowPersistenceTests:
    def setup_method(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(
            self.engine,
            tables=[OddsMarketSnapshot.__table__, PersistedOddsObservation.__table__],
        )

    def teardown_method(self):
        self.engine.dispose()

    def counts(self, session):
        return (
            session.scalar(select(func.count()).select_from(OddsMarketSnapshot)),
            session.scalar(select(func.count()).select_from(PersistedOddsObservation)),
        )

    def complete_rows(self):
        return [row("book-a", "home", 2.1), row("book-a", "draw", 3.1), row("book-a", "away", 3.2)]

    def test_disabled_flag_is_noop_and_preserves_legacy_markets(self):
        item = match(self.complete_rows())
        before = dict(item.markets)
        with Session(self.engine) as session:
            result = persist_normalized_match_shadow(session, item, enabled=False)
            assert result.enabled is False
            assert result.observations_seen == 0
            assert self.counts(session) == (0, 0)
        assert item.markets == before

    def test_enabled_persists_only_complete_same_book_market(self):
        item = match(self.complete_rows() + [row("book-b", "home", 1.9)])
        before = dict(item.markets)
        with Session(self.engine) as session:
            result = persist_normalized_match_shadow(session, item, enabled=True)
            assert result.observations_seen == 4
            assert result.markets_executable == 1
            assert result.snapshots_created == 1
            assert result.observations_unassigned == 1
            assert self.counts(session) == (1, 3)
            session.commit()
        assert item.markets == before

    def test_retry_is_idempotent(self):
        item = match(self.complete_rows())
        with Session(self.engine) as session:
            first = persist_normalized_match_shadow(session, item, enabled=True)
            session.commit()
            second = persist_normalized_match_shadow(session, item, enabled=True)
            session.commit()
            assert first.snapshots_created == 1
            assert second.snapshots_idempotent == 1
            assert self.counts(session) == (1, 3)

    def test_database_failure_is_reported_and_does_not_change_legacy_dto(self):
        item = match(self.complete_rows())
        before = dict(item.markets)
        with Session(self.engine) as session:
            session.execute(text("""
                CREATE TRIGGER reject_shadow_child
                BEFORE INSERT ON odds_observations
                BEGIN SELECT RAISE(ABORT, "forced shadow failure"); END
            """))
            session.commit()
            result = persist_normalized_match_shadow(session, item, enabled=True)
            assert result.persistence_errors == 1
            assert result.snapshots_created == 0
            assert self.counts(session) == (0, 0)
        assert item.markets == before


    def test_caller_rollback_removes_shadow_rows(self):
        item = match(self.complete_rows())
        with Session(self.engine) as session:
            result = persist_normalized_match_shadow(session, item, enabled=True)
            assert result.snapshots_created == 1
            assert self.counts(session) == (1, 3)
            session.rollback()
            assert self.counts(session) == (0, 0)

    def test_one_market_failure_does_not_abort_other_markets(self):
        rows = self.complete_rows() + [
            row("book-b", "home", 2.2),
            row("book-b", "draw", 3.3),
            row("book-b", "away", 3.7),
        ]
        item = match(rows)
        with Session(self.engine) as session:
            session.execute(text("""
                CREATE TRIGGER reject_book_a_shadow_child
                BEFORE INSERT ON odds_observations
                WHEN (
                    SELECT bookmaker_key FROM odds_market_snapshots
                    WHERE id = NEW.snapshot_id
                ) = "book-a"
                BEGIN SELECT RAISE(ABORT, "forced book-a failure"); END
            """))
            session.commit()
            result = persist_normalized_match_shadow(session, item, enabled=True)
            assert result.markets_executable == 2
            assert result.persistence_errors == 1
            assert result.snapshots_created == 1
            assert self.counts(session) == (1, 3)
            stored = session.scalar(select(OddsMarketSnapshot))
            assert stored.bookmaker_key == "book-b"
            session.rollback()
            assert self.counts(session) == (0, 0)
