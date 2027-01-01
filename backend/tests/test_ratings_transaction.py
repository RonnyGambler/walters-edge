"""Regression tests for ratings transaction ownership and HFA cache publication."""
import datetime as dt
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

import tests._shims  # noqa: F401
from app import pipeline, tasks


class _Rows:
    def scalars(self):
        return self

    def all(self):
        return []


class _DB:
    def __init__(self):
        self.commit = Mock()
        self.execute = Mock(return_value=_Rows())
        self.get = Mock(return_value=None)
        self.merge = Mock()


class RatingsTransactionTests(unittest.TestCase):
    def _compute(self, *, commit):
        db = _DB()
        engine = Mock()
        engine.power_ratings.return_value = ({}, 0.42)
        engine.rating_index.return_value = {}
        now = dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)
        with patch.object(pipeline, "SPORT_CFG", {"SOC": {}}), \
             patch.object(pipeline, "ENGINE", engine), \
             patch.object(pipeline, "now", return_value=now), \
             patch.object(pipeline.cache, "set_json") as set_cache:
            result = pipeline.recompute_ratings(db, commit=commit)
            return db, result, set_cache

    def test_caller_owned_transaction_defers_cache_publication(self):
        db, result, set_cache = self._compute(commit=False)
        self.assertEqual(result, {"SOC": 0.42})
        db.commit.assert_not_called()
        set_cache.assert_not_called()

    def test_legacy_default_commits_before_publishing_cache(self):
        db = _DB()
        engine = Mock()
        engine.power_ratings.return_value = ({}, 0.42)
        engine.rating_index.return_value = {}
        events = Mock()
        events.attach_mock(db.commit, "commit")
        with patch.object(pipeline, "SPORT_CFG", {"SOC": {}}), \
             patch.object(pipeline, "ENGINE", engine), \
             patch.object(pipeline, "now", return_value=dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)), \
             patch.object(pipeline.cache, "set_json") as set_cache:
            events.attach_mock(set_cache, "cache")
            result = pipeline.recompute_ratings(db)
        self.assertEqual(result, {"SOC": 0.42})
        self.assertEqual(events.mock_calls, [
            unittest.mock.call.commit(),
            unittest.mock.call.cache("hfa:SOC", 0.42, 14 * 86400),
        ])

    def test_explicit_publication_writes_each_sport(self):
        with patch.object(pipeline.cache, "set_json") as set_cache:
            pipeline.publish_rating_hfa({"SOC": 0.4, "NBA": 1.2})
        self.assertEqual(set_cache.call_args_list, [
            unittest.mock.call("hfa:SOC", 0.4, 14 * 86400),
            unittest.mock.call("hfa:NBA", 1.2, 14 * 86400),
        ])


class RatingsTaskPublicationTests(unittest.TestCase):
    def test_bootstrap_publishes_only_after_session_scope_exits(self):
        events = []

        @contextmanager
        def scope():
            yield object()
            events.append("commit")

        with patch.object(tasks, "init_db"), \
             patch.object(tasks, "session_scope", side_effect=scope), \
             patch.object(tasks.pipeline, "ingest_results"), \
             patch.object(tasks.pipeline, "recompute_ratings", return_value={"SOC": 0.4}), \
             patch.object(tasks.pipeline, "publish_rating_hfa", side_effect=lambda _: events.append("publish")), \
             patch.object(tasks, "refresh_prematch_odds"), \
             patch.object(tasks, "refresh_injuries"), \
             patch.object(tasks, "regenerate_top5"):
            tasks.bootstrap()
        self.assertEqual(events, ["commit", "publish"])


    def test_daily_ratings_task_publishes_after_session_scope_exits(self):
        events = []

        @contextmanager
        def scope():
            yield object()
            events.append("commit")

        with patch.object(tasks, "init_db"), \
             patch.object(tasks, "session_scope", side_effect=scope), \
             patch.object(tasks.pipeline, "ingest_results"), \
             patch.object(tasks.pipeline, "settle_predictions"), \
             patch.object(tasks.pipeline, "recompute_ratings", return_value={"SOC": 0.4}), \
             patch.object(tasks.pipeline, "publish_rating_hfa", side_effect=lambda _: events.append("publish")), \
             patch("app.engine.shadow_settlement.settle_soccer_shadow_predictions", return_value=0), \
             patch("app.engine.pipeline.run_all"), \
             patch.object(tasks.top5, "generate_and_store", return_value=[]):
            tasks.recalculate_ratings_and_top5()
        self.assertEqual(events, ["commit", "publish"])

    def test_bootstrap_does_not_publish_after_rollback(self):
        events = []

        @contextmanager
        def scope():
            try:
                yield object()
            except Exception:
                events.append("rollback")
                raise
            else:
                events.append("commit")

        with patch.object(tasks, "init_db"), \
             patch.object(tasks, "session_scope", side_effect=scope), \
             patch.object(tasks.pipeline, "ingest_results", side_effect=RuntimeError("ingest failed")), \
             patch.object(tasks.pipeline, "publish_rating_hfa", side_effect=lambda _: events.append("publish")):
            tasks.bootstrap()
        self.assertEqual(events, ["rollback"])


if __name__ == "__main__":
    unittest.main()
