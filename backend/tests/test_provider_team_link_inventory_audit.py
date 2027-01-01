"""Offline collision/provenance inventory audit tests."""
import unittest

from app.providers.odds.team_link_inventory_audit import (
    ProviderTeamLinkRecord,
    audit_provider_team_link_inventory,
)


def link(**changes):
    values = dict(
        provider="api_sports",
        sport="NBA",
        provider_team_id="161",
        canonical_team_id=10,
        provenance_status="verified",
        evidence_ref="fixture:game-1",
    )
    values.update(changes)
    return ProviderTeamLinkRecord(**values)


class ProviderTeamLinkInventoryAuditTests(unittest.TestCase):
    def test_verified_unique_inventory_is_clean(self):
        result = audit_provider_team_link_inventory([
            link(provider_team_id="161", canonical_team_id=10),
            link(provider_team_id="162", canonical_team_id=11),
        ])
        self.assertEqual(result.status, "clean")
        self.assertEqual((result.records, result.verified_records), (2, 2))
        self.assertEqual(result.issues, ())

    def test_same_namespace_key_with_different_targets_is_conflicting(self):
        result = audit_provider_team_link_inventory([
            link(canonical_team_id=10),
            link(canonical_team_id=11),
        ])
        self.assertEqual(result.status, "review_required")
        self.assertIn("conflicting_targets", {issue.status for issue in result.issues})

    def test_duplicate_namespace_key_same_target_is_still_flagged(self):
        result = audit_provider_team_link_inventory([link(), link()])
        self.assertIn("duplicate_namespace_key", {issue.status for issue in result.issues})

    def test_unproven_and_unknown_provenance_are_reported(self):
        result = audit_provider_team_link_inventory([
            link(provenance_status="unproven", evidence_ref=None),
            link(provider_team_id="162", canonical_team_id=11,
                 provenance_status="unknown", evidence_ref=None),
        ])
        self.assertEqual((result.unproven_records, result.unknown_records), (1, 1))
        self.assertEqual(
            sum(issue.status == "unproven_link" for issue in result.issues), 2
        )

    def test_multiple_external_ids_for_one_canonical_team_are_review_only(self):
        result = audit_provider_team_link_inventory([
            link(provider_team_id="161", canonical_team_id=10),
            link(provider_team_id="999", canonical_team_id=10),
        ])
        self.assertEqual(result.status, "review_required")
        self.assertIn(
            "multiple_external_ids_for_canonical_team",
            {issue.status for issue in result.issues},
        )

    def test_equal_numeric_ids_in_different_provider_namespaces_are_independent(self):
        result = audit_provider_team_link_inventory([
            link(provider="api_sports", provider_team_id="161", canonical_team_id=10),
            link(provider="the_odds_api", provider_team_id="161", canonical_team_id=20),
        ])
        self.assertEqual(result.status, "clean")

    def test_equal_numeric_ids_in_different_sports_are_independent(self):
        result = audit_provider_team_link_inventory([
            link(sport="NBA", provider_team_id="161", canonical_team_id=10),
            link(sport="SOC", provider_team_id="161", canonical_team_id=20),
        ])
        self.assertEqual(result.status, "clean")

    def test_invalid_boolean_canonical_id_is_rejected(self):
        result = audit_provider_team_link_inventory([link(canonical_team_id=True)])
        self.assertEqual((result.status, result.reason), ("rejected", "invalid_link_record"))

    def test_verified_mapping_requires_evidence_reference(self):
        result = audit_provider_team_link_inventory([
            link(provenance_status="verified", evidence_ref=None)
        ])
        self.assertEqual(result.status, "rejected")

    def test_non_iterable_or_invalid_record_is_rejected(self):
        self.assertEqual(
            audit_provider_team_link_inventory(None).reason, "records_not_iterable"
        )
        self.assertEqual(
            audit_provider_team_link_inventory([object()]).reason, "invalid_record_type"
        )


if __name__ == "__main__":
    unittest.main()
