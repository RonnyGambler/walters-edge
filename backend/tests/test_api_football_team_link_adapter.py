"""Offline tests for the API-Football Soccer F3a.9 adapter."""
import unittest

from app.providers.odds.api_football_team_link_adapter import (
    API_FOOTBALL_PROVIDER,
    SOCCER_CANONICAL_SPORT,
    adapt_api_football_soccer_team_link,
)


def adapt(**changes):
    values = dict(
        provider=API_FOOTBALL_PROVIDER,
        canonical_sport=SOCCER_CANONICAL_SPORT,
        incoming_api_id=33,
        canonical_team_id=101,
    )
    values.update(changes)
    return adapt_api_football_soccer_team_link(**values)


class ApiFootballSoccerTeamLinkAdapterTests(unittest.TestCase):
    def test_new_id_without_evidence_is_candidate_only(self):
        result = adapt()
        self.assertEqual(result.policy.status, "candidate_only")
        self.assertEqual(result.policy.reason,
                         "new_provider_id_is_candidate_only_until_independent_evidence_is_verified")
        self.assertFalse(result.policy.usable_for_resolution)
        self.assertFalse(result.policy.auto_assign)

    def test_existing_legacy_id_is_unknown_by_default(self):
        result = adapt(existing_api_id=33)
        self.assertEqual(result.policy.status, "legacy_unknown")
        self.assertFalse(result.policy.usable_for_resolution)
        self.assertFalse(result.policy.auto_assign)

    def test_different_incoming_id_is_conflict_and_never_overwrites(self):
        result = adapt(existing_api_id=32, evidence_verified=True,
                       provenance_status="verified")
        self.assertEqual(result.policy.status, "conflict")
        self.assertFalse(result.policy.usable_for_resolution)
        self.assertFalse(result.policy.auto_assign)
        self.assertIsNone(result.policy.canonical_team_id)

    def test_conflict_takes_precedence_over_verified_evidence(self):
        result = adapt(existing_api_id=32, evidence_verified=True)
        self.assertEqual(result.policy.status, "conflict")

    def test_verified_new_link_is_resolvable_but_not_assignable(self):
        result = adapt(evidence_verified=True)
        self.assertEqual(result.policy.status, "evidence_verified")
        self.assertTrue(result.policy.usable_for_resolution)
        self.assertFalse(result.policy.auto_assign)
        self.assertEqual(result.policy.canonical_team_id, 101)

    def test_existing_link_needs_verified_provenance_and_evidence(self):
        result = adapt(existing_api_id=33, provenance_status="verified",
                       evidence_verified=True)
        self.assertEqual(result.policy.status, "evidence_verified")
        self.assertTrue(result.policy.usable_for_resolution)
        self.assertFalse(result.policy.auto_assign)

    def test_existing_link_with_verified_label_but_no_evidence_stays_quarantined(self):
        result = adapt(existing_api_id=33, provenance_status="verified")
        self.assertEqual(result.policy.status, "legacy_unknown")
        self.assertFalse(result.policy.usable_for_resolution)

    def test_unproven_existing_link_stays_quarantined(self):
        result = adapt(existing_api_id=33, provenance_status="unproven")
        self.assertEqual(result.policy.status, "legacy_unknown")

    def test_provider_and_sport_namespaces_are_strict(self):
        wrong_provider = adapt(provider="api_sports", evidence_verified=True)
        wrong_sport = adapt(canonical_sport="NBA", evidence_verified=True)
        self.assertEqual(wrong_provider.policy.status, "rejected")
        self.assertEqual(wrong_sport.policy.status, "rejected")
        self.assertEqual(wrong_provider.policy.reason,
                         "unsupported_provider_or_sport_namespace")

    def test_boolean_and_nonpositive_ids_are_rejected(self):
        for value in (True, 0, -1, "33", 33.0):
            self.assertEqual(adapt(incoming_api_id=value).policy.status, "rejected")
        for value in (True, 0, -1, "33"):
            self.assertEqual(adapt(existing_api_id=value).policy.status, "rejected")
        self.assertEqual(adapt(canonical_team_id=True).policy.status, "rejected")

    def test_invalid_evidence_flag_is_rejected_by_shared_policy(self):
        result = adapt(evidence_verified=1)
        self.assertEqual(result.policy.status, "rejected")

    def test_adapter_preserves_explicit_namespace_and_integer_boundary(self):
        result = adapt(incoming_api_id=161, existing_api_id=None)
        self.assertEqual(result.provider, "api_football")
        self.assertEqual(result.sport, "SOC")
        self.assertEqual(result.incoming_api_id, 161)
        self.assertEqual(result.policy.status, "candidate_only")


if __name__ == "__main__":
    unittest.main()
