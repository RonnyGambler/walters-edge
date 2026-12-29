"""Data freshness regression tests."""
import datetime as dt
from types import SimpleNamespace
from unittest.mock import Mock

import tests._shims  # noqa: F401

from app.pipeline import upsert_odds


def test_cached_quote_keeps_original_provider_timestamp():
    original = dt.datetime(2026, 12, 28, 12, 0, tzinfo=dt.timezone.utc)
    existing = SimpleNamespace(fetched_at=None)
    db = Mock()
    db.scalar.return_value = existing

    upsert_odds(db, 7, "spread", {"line": -3.5}, fetched_at=original)

    assert existing.fetched_at == original
    assert existing.line == -3.5
