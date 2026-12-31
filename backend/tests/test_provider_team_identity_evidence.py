"""Offline tests for game-level provider-team crosswalk evidence."""
import unittest

from app.providers.odds.team_identity_evidence import (
    TeamGameIdentityEvidence,
    audit_team_identity_evidence,
)


def row(**changes):
    values = dict(
        provider="api_sports", sport="NBA", provider_team_id="161",
        provider_game_id="game-1", canonical_team_id=10,
        canonical_sport="NBA", venue_role="home",
        evidence_ref="fixture:game-1",
    )
    values.update(changes)
    return TeamGameIdentityEvidence(**values)


class TeamIdentityEvidenceAuditTests(unittest.TestCase):
    def test_verifies_same_mapping_across_two_distinct_games(self):
        result = audit_team_identity_evidence([
            row(provider_game_id="game-1", venue_role="home"),
            row(provider_game_id="game-2", venue_role="away"),
        ])
        self.assertEqual((result.status, result.canonical_team_id, result.distinct_games), ("verified", 10, 2))

    def test_one_game_is_insufficient(self):
        result = audit_team_identity_evidence([row()])
        self.assertEqual(result.reason, "not_enough_distinct_games")

    def test_conflicting_canonical_targets_are_ambiguous_not_majority_voted(self):
        result = audit_team_identity_evidence([
            row(provider_game_id="g1", canonical_team_id=10),
            row(provider_game_id="g2", canonical_team_id=10),
            row(provider_game_id="g3", canonical_team_id=11),
        ])
        self.assertEqual(result.reason, "conflicting_canonical_team_targets")
        self.assertIsNone(result.canonical_team_id)

    def test_canonical_sport_conflict_is_ambiguous(self):
        result = audit_team_identity_evidence([
            row(provider_game_id="g1"),
            row(provider_game_id="g2", canonical_sport="SOC"),
        ])
        self.assertEqual(result.reason, "canonical_sport_conflict")

    def test_mixed_provider_namespace_is_rejected(self):
        result = audit_team_identity_evidence([
            row(provider_game_id="g1"),
            row(provider_game_id="g2", provider="api_football"),
        ])
        self.assertEqual(result.reason, "mixed_provider_team_namespaces")

    def test_duplicate_team_appearance_in_same_provider_game_is_rejected(self):
        result = audit_team_identity_evidence([row(), row(evidence_ref="duplicate-row")])
        self.assertEqual(result.reason, "duplicate_team_appearance_in_provider_game")

    def test_invalid_role_or_missing_evidence_reference_is_rejected(self):
        for changes in ({"venue_role": "neutral"}, {"evidence_ref": ""}):
            with self.subTest(changes=changes):
                result = audit_team_identity_evidence([
                    row(provider_game_id="g1", **changes),
                    row(provider_game_id="g2"),
                ])
                self.assertEqual(result.status, "rejected")

    def test_invalid_boolean_canonical_id_is_rejected(self):
        result = audit_team_identity_evidence([
            row(provider_game_id="g1", canonical_team_id=True),
            row(provider_game_id="g2"),
        ])
        self.assertEqual(result.reason, "invalid_game_level_evidence")

    def test_requires_at_least_two_games_as_a_minimum(self):
        result = audit_team_identity_evidence([row()], minimum_distinct_games=1)
        self.assertEqual(result.reason, "minimum_distinct_games_must_be_at_least_two")

    def test_different_team_can_be_home_or_away_across_games(self):
        result = audit_team_identity_evidence([
            row(provider_game_id="g1", venue_role="home"),
            row(provider_game_id="g2", venue_role="away"),
        ])
        self.assertEqual(result.status, "verified")

    def test_empty_evidence_is_insufficient(self):
        result = audit_team_identity_evidence([])
        self.assertEqual(result.reason, "no_game_level_evidence")


if __name__ == "__main__":
    unittest.main()
