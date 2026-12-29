"""Run a bounded, resumable Premier League fixture-history sync.

Usage from repository root:
  python scripts/backfill_epl_history.py --season 2025 --start 2025-08-01 --end 2026-05-31 --max-pages 1

Each page and its cursor are committed together. The default one-page budget
keeps provider usage explicit; rerun the same command to resume.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.engine.historical_backfill import (  # noqa: E402
    reconcile_fixture_backfill,
    sync_next_fixture_page,
)
from app.ingest.api_football import ApiFootball  # noqa: E402


def _date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Bounded Premier League history backfill")
    parser.add_argument("--season", type=int, required=True, help="season start year, e.g. 2025")
    parser.add_argument("--start", type=_date, required=True)
    parser.add_argument("--end", type=_date, required=True)
    parser.add_argument("--max-pages", type=int, default=1,
                        help="maximum provider pages this invocation may fetch (1-10)")
    parser.add_argument("--dry-run", action="store_true",
                        help="validate scope and print plan without provider calls")
    args = parser.parse_args()

    if args.season < 2000 or args.max_pages < 1 or args.max_pages > 10:
        parser.error("season must be >= 2000 and --max-pages must be between 1 and 10")
    if args.end < args.start:
        parser.error("--end cannot precede --start")
    season_start = dt.date(args.season, 7, 1)
    season_end = dt.date(args.season + 1, 6, 30)
    if args.start < season_start or args.end > season_end:
        parser.error(
            "date range must fall within the selected football season "
            f"({season_start.isoformat()} through {season_end.isoformat()})"
        )

    plan = {
        "provider": "api_football",
        "sport": "SOC",
        "league": "epl",
        "season": args.season,
        "start": args.start.isoformat(),
        "end": args.end.isoformat(),
        "max_pages_this_run": args.max_pages,
    }
    if args.dry_run:
        print(json.dumps({"dry_run": True, **plan}, indent=2))
        return 0
    if not settings.api_football_key:
        parser.error("API_FOOTBALL_KEY is not configured; no request was made")

    api = ApiFootball()
    results = []
    exit_code = 0
    for _ in range(args.max_pages):
        with SessionLocal() as db:
            result = sync_next_fixture_page(
                db, league="epl", start_date=args.start, end_date=args.end,
                season=args.season, api=api,
            )
            db.commit()
        results.append(result)
        if result.get("done"):
            if result["status"] == "awaiting_reconciliation":
                with SessionLocal() as db:
                    reconciled = reconcile_fixture_backfill(
                        db, league="epl", start_date=args.start,
                        end_date=args.end, season=args.season,
                    )
                    db.commit()
                results.append({"reconciliation": reconciled})
                if reconciled.get("complete") is not True:
                    exit_code = 2
            break

    print(json.dumps({"plan": plan, "results": results}, default=str, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
