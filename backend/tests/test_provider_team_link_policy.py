"""Offline tests for fail-closed provider-team quarantine policy."""
import unittest

from app.providers.odds.team_link_policy import classify_provider_team_link


def classify(**changes):
    values = dict(
        provider="api_sports",
        sport="NBA",
        provider_team_id="161",
        canonical_team_id=10,
    )
    values.update(changes)
    return classify_provider_team_link(**values)


class TeamLinkPolicyTests(unittest.TestCase):
    def test_new_unverified_link_is_candidate_only(self):
        result = classify()
        self.assertEqual(result.status, "candidate_only")
        self.assertFalse(result.usable_for_resolution)
        self.assertFalse(result.auto_assign)
        self.assertIsNone(result.canonical_team_id)

    def test_existing_legacy_link_defaults_to_unknown_quarantine(self):
        result = classify(existing_provider_team_id="161")
        self.assertEqual(result.status, "legacy_unknown")
        self.assertFalse(result.usable_for_resolution)
        self.assertFalse(result.auto_assign)

    def test_different_incoming_id_is_conflict_and_never_overwrites(self):
        result = classify(existing_provider_team_id="160", evidence_verified=True,
                          provenance_status="verified")
        self.assertEqual(result.status, "conflict")
        self.assertFalse(result.usable_for_resolution)
        self.assertFalse(result.auto_assign)
        self.assertIsNone(result.canonical_team_id)

    def test_conflict_precedes_verified_evidence(self):
        result = classify(existing_provider_team_id="160", evidence_verified=True)
        self.assertEqual(result.status, "conflict")

    def test_new_link_with_verified_evidence_is_resolvable_not_auto_assigned(self):
        result = classify(evidence_verified=True)
        self.assertEqual(result.status, "evidence_verified")
        self.assertTrue(result.usable_for_resolution)
        self.assertFalse(result.auto_assign)
        self.assertEqual(result.canonical_team_id, 10)

    def test_existing_link_requires_both_verified_status_and_evidence(self):
        result = classify(existing_provider_team_id="161", provenance_status="verified",
                          evidence_verified=True)
        self.assertEqual(result.status, "evidence_verified")
        self.assertTrue(result.usable_for_resolution)
        self.assertFalse(result.auto_assign)

    def test_verified_label_without_evidence_remains_quarantined(self):
        result = classify(existing_provider_team_id="161", provenance_status="verified")
        self.assertEqual(result.status, "legacy_unknown")
        self.assertFalse(result.usable_for_resolution)

    def test_unproven_existing_link_remains_quarantined(self):
        result = classify(existing_provider_team_id="161", provenance_status="unproven",
                          evidence_verified=False)
        self.assertEqual(result.status, "legacy_unknown")
        self.assertFalse(result.usable_for_resolution)

    def test_invalid_identity_and_boolean_team_id_are_rejected(self):
        self.assertEqual(classify(provider=" ").status, "rejected")
        self.assertEqual(classify(canonical_team_id=True).status, "rejected")
        self.assertEqual(classify(evidence_verified=1).status, "rejected")

    def test_provider_namespace_is_required(self):
        result = classify(provider_team_id="")
        self.assertEqual(result.status, "rejected")


if __name__ == "__main__":
    unittest.main()
