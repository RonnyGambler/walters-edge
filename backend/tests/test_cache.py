"""Tests for cache fallback and distributed-lock safety."""
import time
import unittest
import uuid
from unittest.mock import patch

import tests._shims  # noqa: F401

from app import cache
from app.db import engine, SessionLocal
from app.models import KvCache
from sqlalchemy import delete, select


class CacheFallbackTests(unittest.TestCase):
    def setUp(self):
        with cache._memory_lock:
            cache._memory_cache.clear()
        self.redis = patch.object(cache, "_r", None)
        self.redis.start()
        self.addCleanup(self.redis.stop)

    def test_database_failure_uses_memory_for_reads_and_writes(self):
        with patch.object(cache, "_db_set", side_effect=ConnectionError("database down")):
            cache.set_json("critical", {"value": 42}, ttl=60)

        with patch.object(cache, "_db_get", side_effect=ConnectionError("database down")):
            self.assertEqual(cache.get_json("critical"), {"value": 42})

    def test_database_remains_authoritative_when_available(self):
        cache._memory_set("critical", {"value": "stale"}, 60)
        with patch.object(cache, "_db_get", return_value={"value": "current"}):
            self.assertEqual(cache.get_json("critical"), {"value": "current"})

    def test_memory_fallback_respects_ttl(self):
        cache._memory_set("short-lived", {"value": 1}, 0.01)
        time.sleep(0.02)
        with patch.object(cache, "_db_get", side_effect=ConnectionError("database down")):
            self.assertIsNone(cache.get_json("short-lived"))

    def test_lock_fails_closed_if_database_is_unavailable(self):
        with patch("sqlalchemy.dialects.postgresql.insert", side_effect=ConnectionError("database down")):
            self.assertIsNone(cache.try_lock("refresh"))
        self.assertIsNone(cache._memory_get("lock:refresh"))


class AtomicBudgetBatchTests(unittest.TestCase):
    def test_redis_reserves_multiple_counters_atomically(self):
        class FakeRedis:
            def __init__(self):
                self.values = {}
                self.calls = 0

            def eval(self, script, numkeys, *args):
                self.calls += 1
                keys, argv = args[:numkeys], args[numkeys:]
                counts = []
                for i, key in enumerate(keys):
                    current = int(self.values.get(key, 0))
                    limit = int(argv[i * 3])
                    amount = int(argv[i * 3 + 2])
                    if current + amount > limit:
                        return [0]
                    counts.append(current + amount)
                for i, key in enumerate(keys):
                    self.values[key] = counts[i]
                return counts

        fake = FakeRedis()
        with patch.object(cache, "_r", fake):
            self.assertEqual(cache.reserve_budget_batch([
                ("month", 10, 3600, 3), ("day", 4, 3600, 3)
            ]), [3, 3])
            self.assertIsNone(cache.reserve_budget_batch([
                ("month", 10, 3600, 2), ("day", 4, 3600, 2)
            ]))
        self.assertEqual(fake.values, {"month": 3, "day": 3})
        self.assertEqual(fake.calls, 2)

    def test_budget_batch_rejects_duplicate_or_invalid_counters(self):
        with patch.object(cache, "_r", None):
            for budgets in (
                [("same", 5, 60, 1), ("same", 5, 60, 1)],
                [("bad", 5, 60, True)],
                [],
            ):
                with self.subTest(budgets=budgets), self.assertRaises(ValueError):
                    cache.reserve_budget_batch(budgets)

    def test_redis_batch_backend_failure_fails_closed(self):
        class BrokenRedis:
            def eval(self, *args):
                raise ConnectionError("redis unavailable")
        with patch.object(cache, "_r", BrokenRedis()):
            with self.assertRaises(ConnectionError):
                cache.reserve_budget_batch([("month", 10, 3600, 1), ("day", 4, 3600, 1)])


def test_postgres_budget_batch_is_atomic():
    if engine.dialect.name != "postgresql":
        import pytest
        pytest.skip("PostgreSQL transaction behavior is exercised in PostgreSQL CI")
    suffix = uuid.uuid4().hex
    month_key, day_key = f"test-budget-month:{suffix}", f"test-budget-day:{suffix}"
    try:
        assert cache.reserve_budget_batch([
            (month_key, 5, 600, 4), (day_key, 5, 600, 2)
        ]) == [4, 2]
        # The monthly limit rejects this request while the daily counter could
        # still accept it; neither counter may change on a rejected batch.
        assert cache.reserve_budget_batch([
            (month_key, 5, 600, 2), (day_key, 5, 600, 1)
        ]) is None
        with SessionLocal() as db:
            assert db.scalar(select(KvCache.value).where(KvCache.key == month_key)) == 4
            assert db.scalar(select(KvCache.value).where(KvCache.key == day_key)) == 2
    finally:
        with SessionLocal() as db:
            db.execute(delete(KvCache).where(KvCache.key.in_([month_key, day_key])))
            db.commit()


if __name__ == "__main__":
    unittest.main()


class DailyBudgetReservationTests(unittest.TestCase):
    def setUp(self):
        with cache._memory_lock:
            cache._memory_cache.clear()

    def test_redis_budget_reservation_uses_atomic_script(self):
        class FakeRedis:
            def __init__(self):
                self.count = 0
                self.calls = 0
            def eval(self, script, numkeys, key, limit, ttl):
                self.calls += 1
                self.assertion = (numkeys, key, limit, ttl)
                if self.count >= limit:
                    return 0
                self.count += 1
                return self.count

        fake = FakeRedis()
        with patch.object(cache, "_r", fake):
            self.assertEqual(cache.reserve_daily_budget("budget:test", 2, 60), 1)
            self.assertEqual(cache.reserve_daily_budget("budget:test", 2, 60), 2)
            self.assertIsNone(cache.reserve_daily_budget("budget:test", 2, 60))
        self.assertEqual(fake.calls, 3)

    def test_redis_budget_backend_failure_fails_closed(self):
        class BrokenRedis:
            def eval(self, *args):
                raise ConnectionError("redis unavailable")
        with patch.object(cache, "_r", BrokenRedis()):
            with self.assertRaises(ConnectionError):
                cache.reserve_daily_budget("budget:test", 2, 60)

    def test_daily_budget_rejects_invalid_limits(self):
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                cache.reserve_daily_budget("budget:test", value, 60)
