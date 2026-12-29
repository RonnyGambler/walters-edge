import datetime as dt
from types import SimpleNamespace

import tests._shims  # noqa: F401

from app.api.top5 import _history_is_current, _prediction_is_current


UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 29, 19, 0, tzinfo=UTC)
KICKOFF = NOW + dt.timedelta(hours=2)


def test_top5_prediction_requires_positive_stake_and_recent_pre_kickoff_timestamp():
    match = SimpleNamespace(kickoff=KICKOFF)
    fresh = SimpleNamespace(updated_at=NOW - dt.timedelta(minutes=10), units=0.5)
    assert _prediction_is_current(fresh, match, NOW, max_age_minutes=60)

    zero_stake = SimpleNamespace(updated_at=NOW - dt.timedelta(minutes=10), units=0.0)
    assert not _prediction_is_current(zero_stake, match, NOW, max_age_minutes=60)

    stale = SimpleNamespace(updated_at=NOW - dt.timedelta(minutes=61), units=0.5)
    assert not _prediction_is_current(stale, match, NOW, max_age_minutes=60)

    at_kickoff = SimpleNamespace(updated_at=KICKOFF, units=0.5)
    assert not _prediction_is_current(at_kickoff, match, NOW, max_age_minutes=60)

    after_kickoff = SimpleNamespace(updated_at=KICKOFF + dt.timedelta(minutes=1), units=0.5)
    assert not _prediction_is_current(after_kickoff, match, NOW, max_age_minutes=60)

    missing_timestamp = SimpleNamespace(updated_at=None, units=0.5)
    assert not _prediction_is_current(missing_timestamp, match, NOW, max_age_minutes=60)


def test_top5_cached_history_expires_after_odds_freshness_window():
    fresh = SimpleNamespace(generated_at=NOW - dt.timedelta(minutes=59))
    stale = SimpleNamespace(generated_at=NOW - dt.timedelta(minutes=61))
    future = SimpleNamespace(generated_at=NOW + dt.timedelta(minutes=1))

    assert _history_is_current(fresh, NOW, max_age_minutes=60)
    assert not _history_is_current(stale, NOW, max_age_minutes=60)
    assert not _history_is_current(future, NOW, max_age_minutes=60)
