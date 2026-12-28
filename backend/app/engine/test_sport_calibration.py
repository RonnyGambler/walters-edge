import datetime as dt
import unittest

from app.engine.sport_calibration import build_candidate, prepare_predictions, split_by_date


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
