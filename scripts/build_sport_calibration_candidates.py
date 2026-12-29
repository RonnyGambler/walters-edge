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
import tests._shims  # noqa: E402,F401

from app.db import SessionLocal  # noqa: E402
from app.engine import calibration as cal  # noqa: E402
from app.engine.sport_calibration import build_candidate, load_versioned_prediction_rows  # noqa: E402


SPORTS = ("NBA", "SOC")


def load_rows(db, sport: str):
    return load_versioned_prediction_rows(db, sport)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default=str(Path(cal.__file__).resolve().parent / "calibration_candidates"),
        help="candidate output directory (separate from the live calibration files)",
    )
    parser.add_argument("--min-rows", type=int, default=cal.MIN_VERSIONED_CALIBRATION_ROWS)
    args = parser.parse_args()
    out_dir = Path(args.out_dir)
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

            path = out_dir / f"calibration_candidate_{sport.lower()}.json"
            temporary_path = path.with_suffix(path.suffix + ".tmp")
            temporary_path.write_text(
                json.dumps(candidate, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary_path, path)
            status = "ELEGIBLE PARA REVISIÓN MANUAL" if candidate["eligible_for_admin_activation"] else "NO ELEGIBLE"
            print(f"{sport}: n={candidate['n']} -> {path} (INACTIVO / {status})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
