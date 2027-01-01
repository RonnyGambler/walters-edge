import datetime as dt
import unittest

from app.engine.identity_crosswalk import IdentityRecord, resolve_identity

UTC = dt.timezone.utc
NOW = dt.datetime(2027, 1, 1, 12, tzinfo=UTC)


def row(**overrides):
    values = dict(
        sport="SOC", entity_type="fixture", provider="api_football",
        external_id="9001", internal_id=41, status="verified",
        valid_from=dt.datetime(2026, 1, 1, tzinfo=UTC), valid_to=None,
    )
    values.update(overrides)
    return IdentityRecord(**values)


class IdentityCrosswalkContractTests(unittest.TestCase):
    def resolve(self, records, **overrides):
        query = dict(sport="SOC", entity_type="fixture", provider="api_football",
                     external_id="9001", as_of=NOW)
        query.update(overrides)
        return resolve_identity(records, **query)

    def test_verified_mapping_is_exact_and_namespaced(self):
        result = self.resolve([row()])
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.internal_id, 41)

    def test_unknown_for_different_provider_sport_or_id(self):
        self.assertEqual(self.resolve([row()], provider="the_odds_api").status, "unknown")
        self.assertEqual(self.resolve([row()], sport="NBA").status, "unknown")
        self.assertEqual(self.resolve([row()], external_id="09001").status, "unknown")

    def test_unresolved_does_not_leak_internal_id(self):
        result = self.resolve([row(status="unresolved", internal_id=None)])
        self.assertEqual(result.status, "unresolved")
        self.assertIsNone(result.internal_id)

    def test_conflicting_verified_targets_fail_closed(self):
        result = self.resolve([row(), row(internal_id=42)])
        self.assertEqual(result.status, "conflict")
        self.assertIsNone(result.internal_id)
        self.assertEqual(result.candidate_ids, (41, 42))

    def test_unresolved_competitor_blocks_verified_mapping(self):
        result = self.resolve([row(), row(status="unresolved", internal_id=None)])
        self.assertEqual(result.status, "conflict")
        self.assertIsNone(result.internal_id)

    def test_explicit_conflict_blocks_mapping(self):
        result = self.resolve([row(status="conflict", internal_id=None)])
        self.assertEqual(result.status, "conflict")

    def test_revoked_and_out_of_window_records_are_not_active(self):
        revoked = row(status="revoked", internal_id=None)
        expired = row(valid_to=NOW - dt.timedelta(seconds=1))
        future = row(valid_from=NOW + dt.timedelta(seconds=1))
        self.assertEqual(self.resolve([revoked, expired, future]).status, "unknown")

    def test_active_revocation_suppresses_older_verified_mapping(self):
        revoked = row(status="revoked", internal_id=None,
                      valid_from=dt.datetime(2026, 12, 31, tzinfo=UTC))
        result = self.resolve([row(), revoked])
        self.assertEqual(result.status, "unknown")
        self.assertIsNone(result.internal_id)

    def test_valid_to_is_exclusive(self):
        result = self.resolve([row(valid_to=NOW)])
        self.assertEqual(result.status, "unknown")

    def test_rejects_naive_as_of_and_invalid_verified_record(self):
        with self.assertRaises(ValueError):
            self.resolve([row()], as_of=dt.datetime(2027, 1, 1, 12))
        with self.assertRaises(ValueError):
            self.resolve([row(internal_id=None)])

    def test_rejects_invalid_interval(self):
        with self.assertRaises(ValueError):
            self.resolve([row(valid_to=dt.datetime(2025, 1, 1, tzinfo=UTC))])


if __name__ == "__main__":
    unittest.main()
