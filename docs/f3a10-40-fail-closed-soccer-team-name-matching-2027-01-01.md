# F3a.10.40 — fail-closed soccer team-name matching

**Date:** 2027-01-01

## Finding

The canonical Soccer team resolver `backend/app/pipeline.py::team_for` calls `best_match` over every stored Soccer team name. Before this change, `backend/app/ingest/names.py::best_match`:
- assigned a minimum similarity score of 0.85 whenever either cleaned label was a substring of the other;
- selected the first highest-scoring candidate, even when another candidate had the same score;
- had no distinction between senior teams and youth/reserve/women/academy variants.

This bypassed the stricter odds-event label matching introduced in F3a.10.33: an incoming event could be prevented from attaching to a senior fixture by `same()`, while a team lookup could still collapse a provider label onto a senior canonical Team.

## Correction

- Removed the substring score boost.
- Added a small explicit alias equivalence for Brighton / Brighton & Hove Albion, preserving the documented intended mapping.
- Reject matches when only one label carries a known squad suffix: U18/U19/U21/U23, reserve(s), academy, women/ladies, II/III, or G League.
- Reject differing squad suffixes.
- Abstain when the best similarity score is tied between candidates.
- Preserve exact normalized matches and existing normalization of punctuation, diacritics and known club suffixes.

No fuzzy alias table is inferred from the database. Additional aliases require explicit evidence and tests.

## Regression coverage

`backend/tests/test_team_name_identity.py` covers:
1. Explicit Brighton alias compatibility.
2. Inter vs Inter Milan abstention.
3. Senior vs U21 abstention in both directions.
4. U21 vs U23 abstention.
5. Existing normalization behavior.
6. Tied best candidates abstain.

## Compatibility and limitations

This is deliberately conservative. Some provider labels previously accepted by fuzzy matching may now fail to resolve and create an unresolved/new team record through the existing caller path. That is preferable to silently attaching a youth/reserve or unrelated club to a canonical senior team, but it makes future alias coverage important.

This does not create a provider identity crosswalk, does not map NBA teams, and does not change canonical IDs or historical rows. A full reviewed alias registry remains a separate task.

## Verification

CI must pass on the exact PR head before merge. No provider requests, credits, database reads, schema changes, backfills or deployments were used.
