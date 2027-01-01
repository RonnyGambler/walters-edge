"""Offline tests for pure provider-team decision telemetry envelopes."""
import unittest
from datetime import datetime, timezone, timedelta

from app.providers.odds.api_football_team_link_adapter import (
    adapt_api_football_soccer_team_link,
)
from app.providers.odds.team_link_decision_events import (
    build_provider_team_link_decision_event,
)


def decision(**changes):
    values = dict(
        provider="api_football",
        canonical_sport="SOC",
        incoming_api_id=33,
        canonical_team_id=101,
    )
    values.update(changes)
    return adapt_api_football_soccer_team_link(**values)


class ProviderTeamLinkDecisionEventTests(unittest.TestCase):
    def test_builds_bounded_candidate_event(self):
        event = build_provider_team_link_decision_event(
            decision=decision(),
            source_boundary="pipeline.attach_fixtures",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
        )
        self.assertIsNotNone(event)
        self.assertEqual(event.decision_status, "candidate_only")
        self.assertEqual(event.provider, "api_football")
        self.assertEqual(event.sport, "SOC")
        self.assertEqual(event.incoming_provider_team_id, "33")
        self.assertEqual(event.legacy_field, "Team.api_id")
        self.assertEqual(len(event.event_fingerprint), 64)

    def test_conflict_event_preserves_both_ids_without_mutation(self):
        event = build_provider_team_link_decision_event(
            decision=decision(existing_api_id=32),
            source_boundary="pipeline.ingest_results",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
        )
        self.assertEqual(event.decision_status, "conflict")
        self.assertEqual(event.incoming_provider_team_id, "33")
        self.assertEqual(event.existing_legacy_provider_team_id, "32")
        self.assertIsNone(event.canonical_team_id)

    def test_same_decision_at_different_times_has_same_fingerprint(self):
        first = build_provider_team_link_decision_event(
            decision=decision(),
            source_boundary="pipeline.attach_fixtures",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
        )
        second = build_provider_team_link_decision_event(
            decision=decision(),
            source_boundary="pipeline.attach_fixtures",
            observed_at=datetime(2026, 12, 31, 13, tzinfo=timezone.utc),
        )
        self.assertEqual(first.event_fingerprint, second.event_fingerprint)
        self.assertNotEqual(first.observed_at, second.observed_at)

    def test_different_existing_id_changes_fingerprint(self):
        first = build_provider_team_link_decision_event(
            decision=decision(existing_api_id=32),
            source_boundary="pipeline.attach_fixtures",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
        )
        second = build_provider_team_link_decision_event(
            decision=decision(existing_api_id=31),
            source_boundary="pipeline.attach_fixtures",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
        )
        self.assertNotEqual(first.event_fingerprint, second.event_fingerprint)

    def test_evidence_hash_and_policy_version_change_fingerprint(self):
        base = dict(
            decision=decision(evidence_verified=True),
            source_boundary="inventory.read_only",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
        )
        first = build_provider_team_link_decision_event(**base, evidence_hash="a" * 64)
        second = build_provider_team_link_decision_event(**base, evidence_hash="b" * 64)
        third = build_provider_team_link_decision_event(
            **base, evidence_hash="a" * 64, policy_version="f3a7-v2"
        )
        self.assertNotEqual(first.event_fingerprint, second.event_fingerprint)
        self.assertNotEqual(first.event_fingerprint, third.event_fingerprint)

    def test_evidence_reference_is_metadata_not_raw_payload(self):
        event = build_provider_team_link_decision_event(
            decision=decision(evidence_verified=True),
            source_boundary="inventory.read_only",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
            evidence_ref="evidence-manifest:abc123",
            evidence_hash="a" * 64,
        )
        self.assertEqual(event.evidence_ref, "evidence-manifest:abc123")
        self.assertEqual(event.evidence_hash, "a" * 64)

    def test_rejects_naive_or_invalid_timestamps(self):
        self.assertIsNone(build_provider_team_link_decision_event(
            decision=decision(),
            source_boundary="test",
            observed_at=datetime(2026, 12, 31, 12),
        ))
        self.assertIsNone(build_provider_team_link_decision_event(
            decision=decision(), source_boundary="test", observed_at="now"
        ))

    def test_rejects_unbounded_or_unknown_source_boundary(self):
        for boundary in ("unknown.callsite", "x" * 200, " pipeline.attach_fixtures"):
            self.assertIsNone(build_provider_team_link_decision_event(
                decision=decision(),
                source_boundary=boundary,
                observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
            ))

    def test_rejects_malformed_evidence_metadata(self):
        for kwargs in (
            {"evidence_ref": "x" * 161},
            {"evidence_hash": "not-a-sha256"},
            {"policy_version": "x" * 33},
        ):
            self.assertIsNone(build_provider_team_link_decision_event(
                decision=decision(evidence_verified=True),
                source_boundary="test",
                observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
                **kwargs,
            ))

    def test_rejects_invalid_adapter_result_and_wrong_namespace(self):
        invalid = decision(provider="api_sports")
        self.assertIsNone(build_provider_team_link_decision_event(
            decision=invalid,
            source_boundary="test",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
        ))
        self.assertIsNone(build_provider_team_link_decision_event(
            decision=None,
            source_boundary="test",
            observed_at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
        ))

    def test_normalizes_aware_timestamps_to_utc(self):
        event = build_provider_team_link_decision_event(
            decision=decision(),
            source_boundary="test",
            observed_at=datetime(
                2026, 12, 31, 7, tzinfo=timezone(timedelta(hours=-5))
            ),
        )
        self.assertEqual(event.observed_at.hour, 12)
        self.assertEqual(event.observed_at.utcoffset(), timedelta(0))


if __name__ == "__main__":
    unittest.main()
