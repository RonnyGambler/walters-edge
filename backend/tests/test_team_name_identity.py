import unittest

from app.ingest.names import best_match, clean


class SoccerTeamNameIdentityTests(unittest.TestCase):
    def test_explicit_brighton_alias_remains_supported(self):
        self.assertEqual(
            best_match("Brighton & Hove Albion", ["Brighton"]),
            "Brighton",
        )

    def test_exact_normalized_label_takes_priority_over_alias(self):
        self.assertEqual(
            best_match(
                "Brighton & Hove Albion",
                ["Brighton", "Brighton & Hove Albion"],
            ),
            "Brighton & Hove Albion",
        )

    def test_multiple_distinct_labels_with_same_normalization_abstain(self):
        self.assertIsNone(
            best_match(
                "Manchester City",
                ["Manchester City FC", "Manchester City"],
            )
        )

    def test_ambiguous_explicit_alias_candidates_abstain(self):
        self.assertIsNone(
            best_match(
                "Brighton & Hove Albion",
                ["Brighton", "Brighton FC"],
            )
        )

    def test_generator_candidates_are_supported(self):
        self.assertEqual(
            best_match("Brighton & Hove Albion", iter(["Brighton"])),
            "Brighton",
        )

    def test_inter_does_not_match_inter_milan_by_substring(self):
        self.assertIsNone(best_match("Inter", ["Inter Milan"]))

    def test_under_21_team_does_not_match_senior_team(self):
        self.assertIsNone(best_match("Manchester City U21", ["Manchester City"]))
        self.assertIsNone(best_match("Manchester City", ["Manchester City U21"]))

    def test_different_squad_suffixes_do_not_match(self):
        self.assertIsNone(best_match("Arsenal U21", ["Arsenal U23"]))

    def test_unicode_and_known_club_suffix_normalization_remain(self):
        self.assertEqual(clean("Atlético Madrid CF"), "atlético madrid")
        self.assertEqual(best_match("Manchester City FC", ["Manchester City"]), "Manchester City")


if __name__ == "__main__":
    unittest.main()
