"""Offline tests for audit-only API-Football Team.api_id link policy."""
import unittest

from app.providers.odds.api_football_team_link_audit import audit_api_football_team_link


class ApiFootballTeamLinkAuditTests(unittest.TestCase):
    def audit(self, **changes):
        values = dict(canonical_sport="SOC", existing_api_id=None, incoming_api_id=33)
        values.update(changes)
        return audit_api_football_team_link(**values)

    def test_missing_link_is_candidate_not_verified_assignment(self):
        result = self.audit()
        self.assertEqual(result.status, "candidate_only")

    def test_equal_existing_id_is_not_proof_of_provenance(self):
        result = self.audit(existing_api_id=33)
        self.assertEqual(result.status, "already_equal_unproven")

    def test_different_existing_id_is_conflict_and_never_overwritten(self):
        result = self.audit(existing_api_id=44)
        self.assertEqual(result.status, "conflict")

    def test_non_soccer_team_is_rejected(self):
        self.assertEqual(self.audit(canonical_sport="NBA").status, "rejected")

    def test_invalid_incoming_ids_are_rejected(self):
        for value in (None, 0, -1, True, "33"):
            with self.subTest(value=value):
                self.assertEqual(self.audit(incoming_api_id=value).status, "rejected")

    def test_invalid_existing_id_is_rejected(self):
        for value in (0, -1, True, "33"):
            with self.subTest(value=value):
                self.assertEqual(self.audit(existing_api_id=value).status, "rejected")

    def test_conflict_direction_is_symmetric_and_never_suggests_overwrite(self):
        a = self.audit(existing_api_id=33, incoming_api_id=44)
        b = self.audit(existing_api_id=44, incoming_api_id=33)
        self.assertEqual(a.status, "conflict")
        self.assertEqual(b.status, "conflict")

    def test_audit_has_no_assignment_payload(self):
        result = self.audit()
        self.assertFalse(hasattr(result, "api_id"))
        self.assertFalse(hasattr(result, "canonical_team_id"))


if __name__ == "__main__":
    unittest.main()
