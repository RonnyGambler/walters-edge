"""Synthetic-only F3a.4 contract tests; no real mappings are asserted."""
import json
from pathlib import Path
import unittest

from app.providers.odds.team_identity_evidence import (
    TeamGameIdentityEvidence,
    audit_team_identity_evidence,
)
from app.providers.odds.team_identity_resolution import (
    ProviderTeamIdentity,
    VerifiedProviderTeamMapping,
    resolve_provider_team,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "provider_team_identity_f3a4.json"


def load_fixture():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def evidence_rows(case):
    return [
        TeamGameIdentityEvidence(
            provider=case["provider"],
            sport=case["sport"],
            provider_team_id=case["provider_team_id"],
            provider_game_id=game["provider_game_id"],
            canonical_team_id=case["canonical_team_id"],
            canonical_sport=case["canonical_sport"],
            venue_role=game["venue_role"],
            evidence_ref=game["evidence_ref"],
        )
        for game in case["games"]
    ]


class TeamIdentityF3a4SyntheticFixtureTests(unittest.TestCase):
    def test_fixture_set_is_explicitly_synthetic(self):
        data = load_fixture()
        self.assertEqual(data["evidence_class"], "synthetic_contract_test_only")
        self.assertIn("invented test vectors", data["warning"])

    def test_all_soccer_and_nba_cases_pass_game_level_evidence_audit(self):
        data = load_fixture()
        self.assertEqual(len(data["cases"]), 4)
        for case in data["cases"]:
            with self.subTest(sport=case["sport"], provider_team_id=case["provider_team_id"]):
                result = audit_team_identity_evidence(evidence_rows(case))
                self.assertEqual(result.status, "verified")
                self.assertEqual(result.canonical_team_id, case["canonical_team_id"])
                self.assertEqual(result.distinct_games, 2)

    def test_only_verified_audit_results_can_become_resolver_mappings(self):
        data = load_fixture()
        for case in data["cases"]:
            audit = audit_team_identity_evidence(evidence_rows(case))
            self.assertEqual(audit.status, "verified")
            mapping = VerifiedProviderTeamMapping(
                provider=case["provider"],
                sport=case["sport"],
                provider_team_id=case["provider_team_id"],
                canonical_team_id=audit.canonical_team_id,
                canonical_sport=case["canonical_sport"],
                verification_method="synthetic_fixture_contract_test",
                evidence_ref=data["fixture_set"],
            )
            resolved = resolve_provider_team(
                ProviderTeamIdentity(case["provider"], case["sport"], case["provider_team_id"]),
                [mapping],
            )
            self.assertEqual(resolved.status, "resolved")
            self.assertEqual(resolved.canonical_team_id, case["canonical_team_id"])

    def test_display_aliases_are_not_part_of_identity_resolution(self):
        data = load_fixture()
        case = data["cases"][0]
        audit = audit_team_identity_evidence(evidence_rows(case))
        mapping = VerifiedProviderTeamMapping(
            case["provider"], case["sport"], case["provider_team_id"],
            audit.canonical_team_id, case["canonical_sport"],
            "synthetic_fixture_contract_test", data["fixture_set"],
        )
        identity = ProviderTeamIdentity(case["provider"], case["sport"], case["provider_team_id"])
        before = resolve_provider_team(identity, [mapping])
        case["display_aliases"] = ["A completely different display label"]
        after = resolve_provider_team(identity, [mapping])
        self.assertEqual(before, after)

    def test_same_external_id_in_different_provider_namespace_does_not_cross_resolve(self):
        data = load_fixture()
        nba = next(c for c in data["cases"] if c["sport"] == "NBA")
        mapping = VerifiedProviderTeamMapping(
            nba["provider"], nba["sport"], nba["provider_team_id"],
            nba["canonical_team_id"], nba["canonical_sport"],
            "synthetic_fixture_contract_test", data["fixture_set"],
        )
        result = resolve_provider_team(
            ProviderTeamIdentity("the_odds_api", "NBA", nba["provider_team_id"]),
            [mapping],
        )
        self.assertEqual(result.status, "rejected")
        self.assertEqual(result.reason, "provider_team_mapping_not_verified")

    def test_event_id_and_names_without_provider_team_ids_remain_unresolved(self):
        example = load_fixture()["non_resolvable_examples"][0]
        self.assertIsNone(example["provider_team_ids"])
        self.assertEqual(example["expected"], "insufficient")

    def test_conflicting_fixture_target_is_ambiguous_not_majority_resolved(self):
        case = load_fixture()["cases"][0]
        rows = evidence_rows(case)
        rows.append(TeamGameIdentityEvidence(
            provider=case["provider"], sport=case["sport"],
            provider_team_id=case["provider_team_id"],
            provider_game_id="soc-synthetic-004", canonical_team_id=999,
            canonical_sport=case["sport"], venue_role="home",
            evidence_ref="synthetic://soc/004",
        ))
        result = audit_team_identity_evidence(rows)
        self.assertEqual(result.status, "ambiguous")
        self.assertIsNone(result.canonical_team_id)


if __name__ == "__main__":
    unittest.main()
