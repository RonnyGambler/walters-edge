"""Offline tests for the pure API-Football Soccer shadow observer."""
import unittest
from datetime import datetime, timezone

from app.providers.odds.team_link_shadow_observer import (
    observe_api_football_soccer_team_link,
)


NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)


class ApiFootballSoccerTeamLinkShadowObserverTests(unittest.TestCase):
    def observe(self, **changes):
        values = dict(
            canonical_team_id=101,
            incoming_api_id=33,
            existing_api_id=None,
            source_boundary="pipeline.attach_fixtures",
            observed_at=NOW,
        )
        values.update(changes)
        return observe_api_football_soccer_team_link(**values)

    def test_new_link_is_candidate_only_and_has_event(self):
        result = self.observe()
        self.assertEqual(result.decision.policy.status, "candidate_only")
        self.assertIsNotNone(result.event)
        self.assertEqual(result.event.decision_status, "candidate_only")
        self.assertEqual(result.event.source_boundary, "pipeline.attach_fixtures")
        self.assertFalse(result.decision.policy.auto_assign)

    def test_existing_legacy_id_is_quarantined_as_unknown(self):
        result = self.observe(existing_api_id=33)
        self.assertEqual(result.decision.policy.status, "legacy_unknown")
        self.assertEqual(result.event.existing_legacy_provider_team_id, "33")
        self.assertFalse(result.decision.policy.usable_for_resolution)

    def test_different_existing_id_is_conflict_and_both_ids_are_preserved(self):
        result = self.observe(existing_api_id=32)
        self.assertEqual(result.decision.policy.status, "conflict")
        self.assertEqual(result.event.incoming_provider_team_id, "33")
        self.assertEqual(result.event.existing_legacy_provider_team_id, "32")
        self.assertFalse(result.decision.policy.auto_assign)

    def test_rejects_invalid_incoming_id_without_raising(self):
        result = self.observe(incoming_api_id=True)
        self.assertEqual(result.decision.policy.status, "rejected")
        self.assertIsNone(result.event.incoming_provider_team_id)
        self.assertEqual(result.event.decision_status, "rejected")

    def test_rejects_invalid_canonical_team_id(self):
        result = self.observe(canonical_team_id=0)
        self.assertEqual(result.decision.policy.status, "rejected")
        self.assertIsNone(result.event.canonical_team_id)

    def test_rejects_invalid_existing_id(self):
        result = self.observe(existing_api_id=-4)
        self.assertEqual(result.decision.policy.status, "rejected")
        self.assertIsNone(result.event.existing_legacy_provider_team_id)

    def test_unknown_boundary_fails_closed_for_event_creation(self):
        result = self.observe(source_boundary="pipeline.unreviewed_callsite")
        self.assertEqual(result.decision.policy.status, "candidate_only")
        self.assertIsNone(result.event)

    def test_naive_timestamp_fails_closed_for_event_creation(self):
        result = self.observe(observed_at=datetime(2026, 12, 31, 12))
        self.assertEqual(result.decision.policy.status, "candidate_only")
        self.assertIsNone(result.event)

    def test_observer_never_accepts_or_manufactures_verified_evidence(self):
        result = self.observe()
        self.assertNotEqual(result.decision.policy.status, "evidence_verified")
        self.assertFalse(result.decision.policy.usable_for_resolution)
        self.assertFalse(result.decision.policy.auto_assign)

    def test_observation_is_immutable(self):
        result = self.observe()
        with self.assertRaises((AttributeError, TypeError)):
            result.event.decision_status = "evidence_verified"

    def test_missing_canonical_team_is_candidate_without_synthetic_id(self):
        result = self.observe(
            canonical_team_id=None,
            source_boundary="historical_backfill._team",
        )
        self.assertEqual(result.decision.policy.status, "candidate_only")
        self.assertIsNone(result.decision.policy.canonical_team_id)
        self.assertIsNotNone(result.event)
        self.assertIsNone(result.event.canonical_team_id)
        self.assertEqual(result.event.source_boundary, "historical_backfill._team")
        self.assertFalse(result.decision.policy.auto_assign)

    def test_backfill_existing_legacy_id_remains_unknown_without_canonical_id(self):
        result = self.observe(
            canonical_team_id=None,
            existing_api_id=33,
            source_boundary="historical_backfill._team",
        )
        self.assertEqual(result.decision.policy.status, "legacy_unknown")
        self.assertIsNone(result.event.canonical_team_id)

    def test_backfill_different_existing_id_is_conflict_without_canonical_id(self):
        result = self.observe(
            canonical_team_id=None,
            existing_api_id=32,
            source_boundary="historical_backfill._team",
        )
        self.assertEqual(result.decision.policy.status, "conflict")
        self.assertIsNone(result.event.canonical_team_id)
        self.assertEqual(result.event.incoming_provider_team_id, "33")
        self.assertEqual(result.event.existing_legacy_provider_team_id, "32")

    def test_each_reviewed_callsite_is_explicitly_tagged(self):
        for boundary in ("pipeline.attach_fixtures", "pipeline.ingest_results", "historical_backfill._team"):
            result = self.observe(source_boundary=boundary)
            self.assertIsNotNone(result.event)
            self.assertEqual(result.event.source_boundary, boundary)


if __name__ == "__main__":
    unittest.main()
