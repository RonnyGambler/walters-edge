"""Run a read-only, bitemporal NBA efficiency shadow audit against DATABASE_URL.

Examples:
  python scripts/run_nba_efficiency_shadow.py --list-providers
  python scripts/run_nba_efficiency_shadow.py --provider <provider> --start 2025-01-01 --end 2026-12-31
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db import engine
from app.engine.nba_efficiency_shadow import evaluate_nba_efficiency_shadow_from_claims
from app.models import NBATeamGameObservation

UTC = dt.timezone.utc


def _cutoffs(start: dt.date, end: dt.date, step_days: int) -> tuple[dt.datetime, ...]:
    if end < start:
        raise ValueError("--end must be on or after --start")
    if isinstance(step_days, bool) or step_days < 1:
        raise ValueError("--step-days must be positive")
    values = []
    current = start
    while current <= end:
        values.append(dt.datetime.combine(current, dt.time(12, 0), tzinfo=UTC))
        current += dt.timedelta(days=step_days)
    end_cutoff = dt.datetime.combine(end, dt.time(12, 0), tzinfo=UTC)
    if values[-1] != end_cutoff:
        values.append(end_cutoff)
    if len(values) > 120:
        raise ValueError("requested more than 120 cutoffs; increase --step-days")
    return tuple(values)


def _json_default(value: Any):
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def _list_providers(session: Session) -> dict:
    rows = session.execute(
        select(
            NBATeamGameObservation.provider,
            func.count(NBATeamGameObservation.id),
            func.count(func.distinct(NBATeamGameObservation.provider_game_id)),
            func.count(func.distinct(NBATeamGameObservation.provider_team_id)),
            func.min(NBATeamGameObservation.game_date),
            func.max(NBATeamGameObservation.game_date),
        )
        .group_by(NBATeamGameObservation.provider)
        .order_by(NBATeamGameObservation.provider)
    ).all()
    return {
        "mode": "provider_inventory",
        "read_only": True,
        "providers": [
            {
                "provider": row[0],
                "observation_rows": row[1],
                "distinct_provider_games": row[2],
                "distinct_provider_teams": row[3],
                "first_game_date": row[4].isoformat() if row[4] else None,
                "last_game_date": row[5].isoformat() if row[5] else None,
            }
            for row in rows
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-providers", action="store_true")
    parser.add_argument("--provider")
    parser.add_argument("--start", type=dt.date.fromisoformat)
    parser.add_argument("--end", type=dt.date.fromisoformat)
    parser.add_argument("--step-days", type=int, default=30)
    parser.add_argument("--lookback-days", type=int, default=420)
    parser.add_argument("--team-limit", type=int, default=20)
    parser.add_argument("--league-limit", type=int, default=500)
    parser.add_argument("--min-team-games", type=int, default=5)
    parser.add_argument("--min-league-games", type=int, default=30)
    args = parser.parse_args()

    if not args.list_providers:
        if not args.provider or args.start is None or args.end is None:
            parser.error("--provider, --start and --end are required unless --list-providers is used")

    if engine.dialect.name != "postgresql":
        parser.error("the real-history audit requires the configured PostgreSQL DATABASE_URL")

    # SET TRANSACTION READ ONLY is issued before the ORM session can issue a query.
    # The outer transaction is always rolled back; this tool cannot persist changes.
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            with Session(
                bind=connection,
                autoflush=False,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                if args.list_providers:
                    result = _list_providers(session)
                else:
                    cutoffs = _cutoffs(args.start, args.end, args.step_days)
                    report = evaluate_nba_efficiency_shadow_from_claims(
                        session,
                        provider=args.provider,
                        cutoffs=cutoffs,
                        lookback_days=args.lookback_days,
                        team_limit=args.team_limit,
                        league_limit=args.league_limit,
                        min_team_games=args.min_team_games,
                        min_league_games=args.min_league_games,
                    )
                    result = {
                        "mode": "nba_efficiency_shadow",
                        "read_only": True,
                        "provider": args.provider,
                        "cutoff_count": len(cutoffs),
                        "report": asdict(report),
                    }
                print(json.dumps(result, default=_json_default, indent=2, sort_keys=True))
        finally:
            # Never commit the audit transaction, even though it is read-only.
            if transaction.is_active:
                transaction.rollback()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
