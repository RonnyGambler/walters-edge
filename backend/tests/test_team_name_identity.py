import datetime as dt
import unittest

import tests._shims  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.ingest.names import best_match, clean, resolve_team_name
from app.models import Team
from app.pipeline import team_for, upsert_match


class SoccerTeamNameIdentityTests(unittest.TestCase):
    def test_explicit_brighton_alias_remains_supported(self):
        self.assertEqual(best_match("Brighton & Hove Albion", ["Brighton"]), "Brighton")

    def test_exact_normalized_label_takes_priority_over_alias(self):
        self.assertEqual(
            best_match("Brighton & Hove Albion", ["Brighton", "Brighton & Hove Albion"]),
            "Brighton & Hove Albion",
        )

    def test_multiple_distinct_labels_with_same_normalization_abstain(self):
        self.assertIsNone(best_match("Manchester City", ["Manchester City FC", "Manchester City"]))

    def test_ambiguous_explicit_alias_candidates_abstain(self):
        self.assertIsNone(best_match("Brighton & Hove Albion", ["Brighton", "Brighton FC"]))

    def test_generator_candidates_are_supported(self):
        self.assertEqual(best_match("Brighton & Hove Albion", iter(["Brighton"])), "Brighton")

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

    def test_resolver_distinguishes_ambiguous_from_unmatched(self):
        self.assertEqual(
            resolve_team_name("Manchester City", ["Manchester City FC", "Manchester City"]),
            (None, "ambiguous"),
        )
        self.assertEqual(resolve_team_name("New Club", ["Arsenal"]), (None, "unmatched"))

    def test_team_for_refuses_to_create_team_on_ambiguous_identity(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        try:
            with Session(engine) as db:
                db.add_all([
                    Team(sport="SOC", name="Manchester City", short="Manchester City"),
                    Team(sport="SOC", name="Manchester City FC", short="Manchester City FC"),
                ])
                db.commit()
                with self.assertRaisesRegex(ValueError, "ambiguous Soccer team identity"):
                    team_for(db, "SOC", "Manchester City")
                names = db.scalars(select(Team.name).where(Team.sport == "SOC")).all()
                self.assertEqual(set(names), {"Manchester City", "Manchester City FC"})
        finally:
            engine.dispose()


    def test_upsert_match_savepoint_rolls_back_first_team_when_second_is_ambiguous(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        try:
            with Session(engine) as db:
                db.add_all([
                    Team(sport="SOC", name="Manchester City", short="Manchester City"),
                    Team(sport="SOC", name="Manchester City FC", short="Manchester City FC"),
                ])
                db.commit()
                with self.assertRaisesRegex(ValueError, "ambiguous Soccer team identity"):
                    upsert_match(
                        db, "epl", "new-fixture", "New Club", "Manchester City",
                        dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc),
                    )
                names = db.scalars(select(Team.name).where(Team.sport == "SOC")).all()
                self.assertEqual(set(names), {"Manchester City", "Manchester City FC"})
                self.assertNotIn("New Club", names)
        finally:
            engine.dispose()

if __name__ == "__main__":
    unittest.main()
