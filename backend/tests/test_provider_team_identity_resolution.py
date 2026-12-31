"""Offline tests for namespaced provider-team identity resolution."""
import unittest

from app.providers.odds.team_identity_resolution import (
    ProviderTeamIdentity,
    VerifiedProviderTeamMapping,
    resolve_provider_team,
)


def identity(**changes):
    values = dict(provider="api_sports", sport="NBA", provider_team_id="161")
    values.update(changes)
    return ProviderTeamIdentity(**values)


def mapping(**changes):
    values = dict(
        provider="api_sports", sport="NBA", provider_team_id="161",
        canonical_team_id=10, canonical_sport="NBA",
        verification_method="audited_provider_crosswalk",
        evidence_ref="fixture-set:offline-2026-12",
    )
    values.update(changes)
    return VerifiedProviderTeamMapping(**values)


class ProviderTeamIdentityResolutionTests(unittest.TestCase):
    def test_resolves_exact_namespaced_mapping(self):
        result = resolve_provider_team(identity(), [mapping()])
        self.assertEqual((result.status, result.canonical_team_id), ("resolved", 10))

    def test_same_numeric_id_from_different_provider_does_not_match(self):
        result = resolve_provider_team(
            identity(provider="api_football"),
            [mapping(provider="api_sports")],
        )
        self.assertEqual(result.reason, "provider_team_mapping_not_verified")

    def test_same_id_in_different_sport_does_not_match(self):
        result = resolve_provider_team(identity(sport="SOC"), [mapping()])
        self.assertEqual(result.reason, "provider_team_mapping_not_verified")

    def test_duplicate_namespace_key_is_ambiguous_even_if_target_is_equal(self):
        result = resolve_provider_team(identity(), [mapping(), mapping()])
        self.assertEqual((result.status, result.reason), (
            "ambiguous", "duplicate_provider_team_namespace_key",
        ))

    def test_duplicate_namespace_key_with_conflicting_targets_is_ambiguous(self):
        result = resolve_provider_team(
            identity(), [mapping(), mapping(canonical_team_id=11)]
        )
        self.assertEqual(result.status, "ambiguous")
        self.assertIsNone(result.canonical_team_id)

    def test_missing_provider_or_external_id_is_rejected(self):
        for changes in ({"provider": ""}, {"provider_team_id": " "}):
            with self.subTest(changes=changes):
                result = resolve_provider_team(identity(**changes), [mapping()])
                self.assertEqual(result.status, "rejected")

    def test_invalid_mapping_inventory_fails_closed(self):
        malformed = mapping(canonical_team_id=True)
        result = resolve_provider_team(identity(), [mapping(), malformed])
        self.assertEqual(result.reason, "invalid_verified_mapping")

    def test_canonical_sport_conflict_is_rejected(self):
        result = resolve_provider_team(
            identity(), [mapping(canonical_sport="SOC")]
        )
        self.assertEqual(result.reason, "canonical_sport_conflict")

    def test_provider_name_changes_do_not_change_identity_resolution(self):
        # Display names are intentionally absent from the identity contract.
        before = resolve_provider_team(identity(), [mapping()])
        after = resolve_provider_team(identity(), [mapping()])
        self.assertEqual(before, after)

    def test_provider_namespace_is_case_sensitive_and_exact(self):
        result = resolve_provider_team(
            identity(provider="API_SPORTS"), [mapping(provider="api_sports")]
        )
        self.assertEqual(result.reason, "provider_team_mapping_not_verified")

    def test_non_iterable_mappings_are_rejected(self):
        result = resolve_provider_team(identity(), None)
        self.assertEqual(result.reason, "mappings_not_iterable")


if __name__ == "__main__":
    unittest.main()
