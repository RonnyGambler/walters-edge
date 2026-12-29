#!/usr/bin/env python3
"""Evaluate settled SOC 1X2 shadow predictions; report only, never activate."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, ROOT)
from app.db import SessionLocal  # noqa: E402
from app.engine.soccer_shadow_evaluation import evaluate_shadow_rows  # noqa: E402
from app.models import Match, ShadowPrediction  # noqa: E402
from sqlalchemy import select  # noqa: E402


def load_rows(limit):
    with SessionLocal() as db:
        stmt = (
            select(ShadowPrediction, Match)
            .join(Match, Match.id == ShadowPrediction.match_id)
            .where(
                ShadowPrediction.sport == "SOC",
                ShadowPrediction.market == "1x2",
                ShadowPrediction.result.is_not(None),
                ShadowPrediction.settled_at.is_not(None),
                Match.sport == "SOC",
                Match.status == "final",
                Match.home_score.is_not(None),
                Match.away_score.is_not(None),
            )
            .order_by(Match.kickoff.asc(), ShadowPrediction.id.asc())
            .limit(limit)
        )
        rows = []
        for shadow, match in db.execute(stmt):
            expected = ("home_win" if match.home_score > match.away_score else
                        "away_win" if match.home_score < match.away_score else "draw")
            if not isinstance(shadow.result, dict) or shadow.result.get("outcome") != expected:
                continue
            kickoff = match.kickoff
            if kickoff.tzinfo is None:
                kickoff = kickoff.replace(tzinfo=timezone.utc)
            rows.append({
                "kickoff": kickoff,
                "league": shadow.league,
                "season": f"{kickoff.year if kickoff.month >= 7 else kickoff.year - 1}-{(kickoff.year if kickoff.month >= 7 else kickoff.year - 1) + 1}",
                "engine_version": shadow.engine_version,
                "feature_cutoff": shadow.feature_cutoff,
                "predicted_at": shadow.predicted_at,
                "settled_at": shadow.settled_at,
                "prediction": shadow.prediction,
                "result": shadow.result,
            })
        return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=100000)
    parser.add_argument("--train-fraction", type=float, default=0.7)
    parser.add_argument("--min-group", type=int, default=30)
    parser.add_argument("--out", help="optional JSON report path; stdout by default")
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000000 or args.min_group < 1:
        parser.error("limit must be 1..1000000 and min-group >= 1")
    report = evaluate_shadow_rows(
        load_rows(args.limit),
        train_fraction=args.train_fraction,
        min_group=args.min_group,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(rendered + "\n")
    else:
        print(rendered)
    return 0 if report["n_holdout"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
