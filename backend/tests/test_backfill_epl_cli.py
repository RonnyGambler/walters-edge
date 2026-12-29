from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "backfill_epl_history.py"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("API_FOOTBALL_KEY", None)
    env.pop("APIFOOTBALL_KEY", None)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )


def test_epl_backfill_dry_run_is_provider_free_and_prints_exact_scope():
    result = _run(
        "--season", "2025",
        "--start", "2025-08-01",
        "--end", "2026-05-31",
        "--max-pages", "1",
        "--dry-run",
    )

    assert result.returncode == 0, result.stderr
    assert '"dry_run": true' in result.stdout
    assert '"provider": "api_football"' in result.stdout
    assert '"league": "epl"' in result.stdout
    assert '"season": 2025' in result.stdout
    assert '"max_pages_this_run": 1' in result.stdout


def test_epl_backfill_rejects_page_budget_above_hard_limit_before_provider_use():
    result = _run(
        "--season", "2025",
        "--start", "2025-08-01",
        "--end", "2026-05-31",
        "--max-pages", "11",
    )

    assert result.returncode == 2
    assert "--max-pages must be between 1 and 10" in result.stderr

def test_epl_backfill_rejects_dates_outside_selected_season_boundaries():
    for start, end in (
        ("2025-06-30", "2025-08-01"),
        ("2026-06-30", "2026-07-01"),
    ):
        result = _run(
            "--season", "2025",
            "--start", start,
            "--end", end,
            "--max-pages", "1",
        )
        assert result.returncode == 2
        assert "date range must fall within the selected football season" in result.stderr



def test_epl_cli_exits_nonzero_when_reconciliation_is_incomplete(monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("backfill_epl_history_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    class DummySession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def commit(self):
            pass

    monkeypatch.setattr(module.settings, "api_football_key", "test-key")
    monkeypatch.setattr(module, "SessionLocal", DummySession)
    monkeypatch.setattr(module, "ApiFootball", lambda: object())
    monkeypatch.setattr(
        module,
        "sync_next_fixture_page",
        lambda *args, **kwargs: {"done": True, "status": "awaiting_reconciliation"},
    )
    monkeypatch.setattr(
        module,
        "reconcile_fixture_backfill",
        lambda *args, **kwargs: {"status": "partial", "complete": False},
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(SCRIPT), "--season", "2025", "--start", "2025-08-01",
            "--end", "2026-05-31", "--max-pages", "1",
        ],
    )

    assert module.main() == 2
