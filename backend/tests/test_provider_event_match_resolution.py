"""Offline contract tests for the Gate F2 provider-event resolver."""
import datetime as dt
import unittest

from app.providers.odds.event_match_resolution import (
    CanonicalMatchEvidence,
    EventEvidence,
    resolve_provider_event,
)

UTC = dt.timezone.utc
KICKOFF = dt.datetime(2027, 1, 10, 20, 0, tzinfo=UTC)
TOL = dt.timedelta(minutes=30)


def event(**changes):
    values = dict(
        provider="the_odds_api", provider_event_id="evt-1",
        sport="NBA", league="nba", kickoff=KICKOFF,
        home_team_id=10, away_team_id=20, neutral=False,
    )
    values.update(changes)
    return EventEvidence(**values)


def match(**changes):
    values = dict(
        match_id=101, sport="NBA", league="nba", kickoff=KICKOFF,
        home_team_id=10, away_team_id=20, neutral=False,
    )
    values.update(changes)
    return CanonicalMatchEvidence(**values)


class ProviderEventResolutionTests(unittest.TestCase):
    def test_resolves_verified_cross_provider_metadata(self):
        result = resolve_provider_event(event(), [match()], kickoff_tolerance=TOL)
        self.assertEqual((result.status, result.match_id), ("resolved", 101))
        self.assertEqual(result.method, "verified_team_event_metadata")

    def test_resolves_exact_registered_provider_event_identity(self):
        candidate = match(exact_provider="the_odds_api", exact_provider_event_id="evt-1")
        result = resolve_provider_event(event(), [candidate], kickoff_tolerance=TOL)
        self.assertEqual((result.status, result.match_id), ("resolved", 101))
        self.assertEqual(result.method, "provider_event_exact")

    def test_rejects_missing_provider_or_event_id(self):
        for changes in ({"provider": ""}, {"provider_event_id": " "}):
            with self.subTest(changes=changes):
                self.assertEqual(
                    resolve_provider_event(event(**changes), [match()], kickoff_tolerance=TOL).reason,
                    "missing_provider_event_identity",
                )

    def test_rejects_naive_kickoff(self):
        naive = event(kickoff=KICKOFF.replace(tzinfo=None))
        self.assertEqual(
            resolve_provider_event(naive, [match()], kickoff_tolerance=TOL).reason,
            "event_kickoff_not_timezone_aware",
        )

    def test_rejects_kickoff_only_match(self):
        candidate = match(home_team_id=999, away_team_id=998)
        self.assertEqual(
            resolve_provider_event(event(), [candidate], kickoff_tolerance=TOL).status,
            "rejected",
        )

    def test_rejects_reversed_home_away(self):
        candidate = match(home_team_id=20, away_team_id=10)
        self.assertEqual(
            resolve_provider_event(event(), [candidate], kickoff_tolerance=TOL).status,
            "rejected",
        )

    def test_rejects_sport_or_league_conflict(self):
        for changes in ({"sport": "SOC"}, {"league": "other"}):
            with self.subTest(changes=changes):
                self.assertEqual(
                    resolve_provider_event(event(), [match(**changes)], kickoff_tolerance=TOL).status,
                    "rejected",
                )

    def test_rejects_neutral_site_conflict(self):
        self.assertEqual(
            resolve_provider_event(event(neutral=True), [match(neutral=False)], kickoff_tolerance=TOL).status,
            "rejected",
        )

    def test_kickoff_tolerance_is_inclusive_and_timezone_normalized(self):
        candidate = match(kickoff=KICKOFF.astimezone(dt.timezone(dt.timedelta(hours=-5))) + TOL)
        self.assertEqual(
            resolve_provider_event(event(), [candidate], kickoff_tolerance=TOL).status,
            "resolved",
        )

    def test_rejects_outside_kickoff_tolerance(self):
        candidate = match(kickoff=KICKOFF + TOL + dt.timedelta(seconds=1))
        self.assertEqual(
            resolve_provider_event(event(), [candidate], kickoff_tolerance=TOL).status,
            "rejected",
        )

    def test_rejects_ambiguous_candidates(self):
        result = resolve_provider_event(
            event(), [match(match_id=101), match(match_id=102)], kickoff_tolerance=TOL
        )
        self.assertEqual((result.status, result.reason), ("ambiguous", "multiple_canonical_matches_satisfy_evidence"))

    def test_rejects_duplicate_exact_provider_mapping(self):
        rows = [
            match(exact_provider="the_odds_api", exact_provider_event_id="evt-1"),
            match(match_id=102, exact_provider="the_odds_api", exact_provider_event_id="evt-1"),
        ]
        result = resolve_provider_event(event(), rows, kickoff_tolerance=TOL)
        self.assertEqual((result.status, result.reason), ("ambiguous", "duplicate_exact_provider_event_mapping"))

    def test_exact_id_metadata_conflict_fails_closed(self):
        candidate = match(
            exact_provider="the_odds_api", exact_provider_event_id="evt-1",
            home_team_id=777,
        )
        result = resolve_provider_event(event(), [candidate], kickoff_tolerance=TOL)
        self.assertEqual((result.status, result.reason), ("rejected", "exact_id_metadata_conflict"))

    def test_rejects_invalid_tolerance(self):
        result = resolve_provider_event(event(), [match()], kickoff_tolerance=dt.timedelta(seconds=-1))
        self.assertEqual(result.reason, "invalid_kickoff_tolerance")

    def test_rejects_invalid_team_ids(self):
        result = resolve_provider_event(event(home_team_id=True), [match()], kickoff_tolerance=TOL)
        self.assertEqual(result.reason, "invalid_canonical_team_identity")


    def test_rejects_malformed_candidate_even_when_another_candidate_matches(self):
        malformed = match(match_id=102, kickoff=KICKOFF.replace(tzinfo=None))
        result = resolve_provider_event(event(), [match(), malformed], kickoff_tolerance=TOL)
        self.assertEqual((result.status, result.reason), ("rejected", "invalid_candidate_evidence"))

    def test_rejects_partial_exact_provider_identity(self):
        candidate = match(exact_provider="the_odds_api")
        result = resolve_provider_event(event(), [candidate], kickoff_tolerance=TOL)
        self.assertEqual(result.reason, "incomplete_exact_provider_event_identity")

    def test_duplicate_canonical_match_id_is_ambiguous(self):
        rows = [match(), match(sport="SOC")]
        result = resolve_provider_event(event(), rows, kickoff_tolerance=TOL)
        self.assertEqual((result.status, result.reason), ("ambiguous", "duplicate_canonical_match_candidate"))


if __name__ == "__main__":
    unittest.main()
