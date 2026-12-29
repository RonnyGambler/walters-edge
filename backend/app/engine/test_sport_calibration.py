import datetime as dt
import unittest

import tests._shims  # noqa: F401
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Match, ModelPrediction, Team
from app.engine import calibration as cal
from app.engine.sport_calibration import (
    build_candidate, load_versioned_prediction_rows, prepare_predictions, split_by_date,
)


class SportCalibrationTests(unittest.TestCase):
    def test_predictions_are_validated_and_sorted(self):
        rows = [
            ("2026-01-02", 0.7, 1),
            ("2026-01-01", 0.4, 0),
            ("2026-01-03", float("nan"), 1),
            ("2026-01-04", 1.2, 1),
            ("2026-01-05", 0.6, 3),
        ]
        clean = prepare_predictions(rows)
        self.assertEqual([r[0] for r in clean], [dt.date(2026, 1, 1), dt.date(2026, 1, 2)])

    def test_predictions_reject_boolean_and_fractional_outcomes(self):
        clean = prepare_predictions([
            ("2026-01-01", 0.6, True),
            ("2026-01-02", 0.6, 0.8),
            ("2026-01-03", True, 1),
            ("2026-01-04", 0.6, 1),
        ])
        self.assertEqual(clean, [(dt.date(2026, 1, 4), 0.6, 1)])

    def test_split_by_date_never_divides_same_day_observations(self):
        rows = []
        start = dt.date(2026, 1, 1)
        for day in range(10):
            for index in range(5):
                rows.append((start + dt.timedelta(days=day), 0.5 + index / 20, index % 2))
        train, holdout = split_by_date(rows, 0.6)
        self.assertEqual({r[0] for r in train}, {start + dt.timedelta(days=i) for i in range(6)})
        self.assertEqual({r[0] for r in holdout}, {start + dt.timedelta(days=i) for i in range(6, 10)})
        self.assertFalse({r[0] for r in train} & {r[0] for r in holdout})

    def test_train_holdout_split_keeps_each_calendar_date_intact(self):
        start = dt.date(2025, 1, 1)
        rows = []
        for day in range(100):
            for index in range(4):
                probability = 0.35 if index % 2 == 0 else 0.65
                result = int((day + index) % 3 != 0)
                rows.append((start + dt.timedelta(days=day), probability, result))
        candidate = build_candidate(
            "NBA", rows, engine_version="nba-v1",
            source="versioned_production_predictions",
        )
        self.assertTrue(candidate["metrics"])
        self.assertLess(
            dt.date.fromisoformat(candidate["metrics"]["train_end"]),
            dt.date.fromisoformat(candidate["metrics"]["holdout_start"]),
        )
        self.assertFalse(candidate["active"])

    def test_candidate_coefficients_are_fit_only_on_training_partition(self):
        start = dt.date(2025, 1, 1)
        rows = []
        for day in range(100):
            for index in range(4):
                probability = 0.35 if index % 2 == 0 else 0.65
                result = int((day + index) % 3 != 0)
                rows.append((start + dt.timedelta(days=day), probability, result))
        clean = prepare_predictions(rows)
        train, holdout = split_by_date(clean, 0.60)
        expected_a, expected_b = cal.fit_platt(
            [p for _, p, _ in train], [y for _, _, y in train],
        )
        candidate = build_candidate(
            "NBA", rows, engine_version="walters-core-v2",
            source="versioned_production_predictions",
        )
        self.assertEqual(candidate["metrics"]["n_train"], len(train))
        self.assertEqual(candidate["metrics"]["n_holdout"], len(holdout))
        self.assertAlmostEqual(candidate["A"], expected_a)
        self.assertAlmostEqual(candidate["B"], expected_b)

    def test_candidates_are_sport_specific_and_never_auto_activate(self):
        rows = []
        start = dt.date(2024, 1, 1)
        for i in range(400):
            # Deterministic, balanced data with varying probabilities.
            p = 0.35 if i % 4 in (0, 1) else 0.65
            y = int((i % 7) < (2 if p < 0.5 else 5))
            rows.append((start + dt.timedelta(days=i), p, y))
        nba = build_candidate("NBA", rows, engine_version="nba-v1",
                              source="versioned_production_predictions")
        soc = build_candidate("SOC", rows, engine_version="soccer-v1",
                              source="versioned_production_predictions")
        self.assertEqual(nba["sport"], "NBA")
        self.assertEqual(soc["sport"], "SOC")
        self.assertEqual(nba["engine_version"], "nba-v1")
        self.assertEqual(soc["engine_version"], "soccer-v1")
        self.assertFalse(nba["active"])
        self.assertFalse(soc["active"])

    def test_400_total_rows_do_not_meet_300_oos_requirement(self):
        start = dt.date(2024, 1, 1)
        rows = []
        for i in range(400):
            p = 0.35 if i % 4 in (0, 1) else 0.65
            y = int((i % 7) < (2 if p < 0.5 else 5))
            rows.append((start + dt.timedelta(days=i), p, y))
        candidate = build_candidate(
            "NBA", rows, engine_version="walters-core-v2",
            source="versioned_production_predictions",
        )
        self.assertEqual(candidate["metrics"]["n_holdout"], 160)
        self.assertEqual(candidate["provenance"]["n_oos"], 160)
        self.assertFalse(candidate["eligible_for_admin_activation"])
        self.assertIn("300 observaciones OOS", candidate["reason"])

    def test_sport_activation_requires_300_matching_oos_rows(self):
        params = {
            "sport": "NBA",
            "engine_version": cal.production_engine_version("NBA"),
            "n": 750,
            "metrics": {
                "n_holdout": 300,
                "brier_before": 0.25,
                "brier_after": 0.20,
                "logloss_before": 0.70,
                "logloss_after": 0.60,
            },
            "provenance": {
                "sport": "NBA",
                "engine_version": cal.production_engine_version("NBA"),
                "source": "versioned_production_predictions",
                "verified": True,
                "n_versioned": 750,
                "n_oos": 300,
            },
        }
        self.assertTrue(cal.activation_provenance_ok_for_sport(params, "NBA"))
        params["provenance"]["n_oos"] = 299
        self.assertFalse(cal.activation_provenance_ok_for_sport(params, "NBA"))
        params["provenance"]["n_oos"] = 300
        params["metrics"]["n_holdout"] = 299
        self.assertFalse(cal.activation_provenance_ok_for_sport(params, "NBA"))

    def test_calibration_loader_excludes_predictions_updated_after_kickoff(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        kickoff = dt.datetime(2026, 12, 1, 20, tzinfo=dt.timezone.utc)
        with Session(engine) as db:
            home = Team(sport="NBA", name="Home", short="H")
            away = Team(sport="NBA", name="Away", short="A")
            db.add_all([home, away])
            db.flush()
            matches = [
                Match(sport="NBA", league="nba", ext_id=f"cal-{i}",
                      home_id=home.id, away_id=away.id,
                      kickoff=kickoff + dt.timedelta(days=i))
                for i in (0, 1)
            ]
            db.add_all(matches)
            db.flush()
            db.add_all([
                ModelPrediction(
                    match_id=matches[0].id, match_date=matches[0].kickoff,
                    sport="NBA", market="spread", engine_version=cal.production_engine_version("NBA"),
                    side="home", p_raw=0.65, result="win",
                    updated_at=matches[0].kickoff - dt.timedelta(minutes=5),
                ),
                ModelPrediction(
                    match_id=matches[1].id, match_date=matches[1].kickoff,
                    sport="NBA", market="spread", engine_version=cal.production_engine_version("NBA"),
                    side="home", p_raw=0.90, result="loss",
                    updated_at=matches[1].kickoff + dt.timedelta(minutes=5),
                ),
            ])
            db.flush()
            rows, version = load_versioned_prediction_rows(db, "NBA")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][1:], (0.65, 1))
            self.assertEqual(version, cal.production_engine_version("NBA"))
        engine.dispose()

    def test_insufficient_sample_stays_inactive(self):
        candidate = build_candidate(
            "SOC", [("2026-01-01", 0.55, 1)] * 30,
            engine_version="soccer-v1", source="versioned_production_predictions",
        )
        self.assertFalse(candidate["active"])
        self.assertFalse(candidate["eligible_for_admin_activation"])
        self.assertEqual(candidate["A"], 1.0)
        self.assertIn("insuficientes", candidate["reason"])

    def test_one_class_training_sample_stays_inactive(self):
        rows = [(dt.date(2025, 1, 1) + dt.timedelta(days=i), 0.6, 1) for i in range(400)]
        candidate = build_candidate("NBA", rows, engine_version="shared-v2",
                                    source="legacy_shared_engine_predictions")
        self.assertFalse(candidate["active"])
        self.assertFalse(candidate["eligible_for_admin_activation"])
        self.assertEqual(candidate["A"], 1.0)
        self.assertIn("no calibrable", candidate["reason"])

    def test_rejects_unsupported_sport(self):
        with self.assertRaises(ValueError):
            build_candidate("NFL", [], engine_version="v1", source="test")


if __name__ == "__main__":
    unittest.main()
