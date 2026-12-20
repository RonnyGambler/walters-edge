"""Tests for the cache's in-process fallback when its remote store is unavailable."""
import time
import unittest
from unittest.mock import patch

import tests._shims  # noqa: F401

from app import cache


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

    def test_lock_uses_memory_if_database_is_unavailable(self):
        with patch.object(cache, "_db_get", side_effect=ConnectionError("database down")):
            self.assertTrue(cache.try_lock("refresh"))
            self.assertFalse(cache.try_lock("refresh"))
            cache.unlock("refresh")
            self.assertTrue(cache.try_lock("refresh"))


if __name__ == "__main__":
    unittest.main()
