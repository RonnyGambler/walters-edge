#!/usr/bin/env python3
"""Build separate, inactive NBA and soccer calibration candidates from settled DB rows.

The live pipeline selects calibration files by sport. Candidates remain inactive
until their own sport/version provenance and chronological holdout both pass.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT)
import tests._shims  # noqa: E402,F401

from sqlalchemy import select  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import ModelPrediction  # noqa: E402
from app.engine import calibration as cal  # noqa: E402
from app.engine.sport_calibration import build_candidate  # noqa: E402


SPORTS = ("NBA", "SOC")


def load_rows(db, sport: str):
    query = (
        select(ModelPrediction.match_date, ModelPrediction.p_raw, ModelPrediction.result,
               ModelPrediction.engine_version)
        .where(
            ModelPrediction.sport == sport,
            ModelPrediction.market == "spread",
            ModelPrediction.result.in_(("win", "loss")),
            ModelPrediction.p_raw.is_not(None),
            ModelPrediction.engine_version == cal.PRODUCTION_ENGINE_VERSION,
        )
        .order_by(ModelPrediction.match_date, ModelPrediction.id)
    )
    rows = db.execute(query).all()
    versions = {row.engine_version for row in rows if row.engine_version}
    if len(versions) > 1:
        raise RuntimeError(f"{sport}: se encontraron varias versiones de motor: {sorted(versions)}")
    return [(row.match_date, row.p_raw, int(row.result == "win")) for row in rows], (
        next(iter(versions)) if versions else cal.PRODUCTION_ENGINE_VERSION
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=None, help="optional output directory; defaults to runtime calibration directory")
    parser.add_argument("--min-rows", type=int, default=cal.MIN_VERSIONED_CALIBRATION_ROWS)
    args = parser.parse_args()
    out_dir = Path(args.out_dir) if args.out_dir else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        for sport in SPORTS:
            rows, version = load_rows(db, sport)
            # Rows are filtered by sport and the exact production version used by that sport.
            candidate = build_candidate(
                sport, rows, engine_version=version,
                source="versioned_production_predictions", min_rows=args.min_rows,
            )
            candidate["active"] = False
            if candidate["eligible_for_admin_activation"]:
                candidate["reason"] = "mejora ambas métricas en holdout; requiere revisión y activación manual"

            path = (out_dir / f"calibration_candidate_{sport.lower()}.json") if out_dir else Path(cal.sport_calibration_path(sport))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(candidate, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            status = "ELEGIBLE PARA REVISIÓN MANUAL" if candidate["eligible_for_admin_activation"] else "NO ELEGIBLE"
            print(f"{sport}: n={candidate['n']} -> {path} (INACTIVO / {status})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
