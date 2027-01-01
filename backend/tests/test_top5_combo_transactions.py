"""Regression tests for Top5 and combo transaction ownership."""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

import tests._shims  # noqa: F401
from app.api import combo, top5
from app import tasks


class _DB:
    def __init__(self):
        self.add = Mock()
        self.flush = Mock()
        self.commit = Mock()


def test_top5_caller_owned_mode_flushes_without_committing_or_publishing():
    db = _DB()
    payload = {"date": "2027-01-01", "n_candidates": 2, "picks": []}
    with patch.object(top5, "compute", return_value=payload), \
         patch.object(top5, "latest", return_value=None), \
         patch.object(top5.cache, "publish") as publish, \
         patch.object(top5, "logj"):
        result = top5.generate_and_store(db, days=1, commit=False)
        db.flush.assert_called_once()
        db.commit.assert_not_called()
        publish.assert_not_called()
        assert result[0]["version"] == 1
        top5.publish_top5_updates(result)
        publish.assert_called_once()


def test_top5_legacy_mode_commits_before_publishing_each_day():
    db = _DB()
    events = []
    db.commit.side_effect = lambda: events.append("commit")
    payload = {"date": "2027-01-01", "n_candidates": 2, "picks": []}
    with patch.object(top5, "compute", return_value=payload), \
         patch.object(top5, "latest", return_value=None), \
         patch.object(top5.cache, "publish", side_effect=lambda *_: events.append("publish")), \
         patch.object(top5, "logj"):
        top5.generate_and_store(db, days=2)
    assert events == ["commit", "publish", "commit", "publish"]


def test_combo_caller_owned_mode_flushes_without_committing():
    db = _DB()
    with patch.object(combo, "compute_combo", return_value={"combo": {"n_legs": 2}}):
        result = combo.store_combo(db, "2027-01-01", commit=False)
    db.flush.assert_called_once()
    db.commit.assert_not_called()
    assert result["combo"]["n_legs"] == 2


def test_scheduled_top5_publishes_after_session_commit():
    events = []

    @contextmanager
    def scope():
        yield object()
        events.append("commit")

    payloads = [{"date": "2027-01-01", "n_candidates": 1, "picks": [], "version": 1}]
    with patch.object(tasks, "init_db"), \
         patch.object(tasks, "session_scope", side_effect=scope), \
         patch.object(tasks.top5, "generate_and_store", return_value=payloads) as generate, \
         patch.object(tasks.top5, "publish_top5_updates", side_effect=lambda _: events.append("publish")), \
         patch.object(tasks.cache, "mark_source"):
        tasks.regenerate_top5()
    generate.assert_called_once()
    assert generate.call_args.kwargs == {"commit": False}
    assert events == ["commit", "publish"]


def test_scheduled_combo_uses_outer_session_transaction():
    @contextmanager
    def scope():
        yield object()

    with patch.object(tasks, "init_db"), \
         patch.object(tasks, "session_scope", side_effect=scope), \
         patch("app.api.combo.store_combo") as store, \
         patch.object(tasks.cache, "mark_source"):
        tasks.regenerate_combo()
    assert store.call_args.kwargs == {"commit": False}
