# F3a.10.38 — fail-closed canonical match lookup

**Date:** 2027-01-01

## Audit finding

The legacy `backend/app/pipeline.py::find_match` resolved a row by `(league, ext_id)` and returned it without checking the stored sport or canonical participants. Its cross-provider fallback searched by participants and kickoff within ±14 hours, but omitted sport and returned the first row without checking whether the match was unique.

This could attach incoming odds/results to a canonical match with the wrong participants or sport, or arbitrarily select one of multiple nearby same-team fixtures.

## Runtime correction

- Derive expected sport from the existing `LEAGUE_SPORT` mapping.
- Exact `(league, ext_id)` hit must also match expected sport, home team ID and away team ID; otherwise raise an explicit identity conflict.
- Cross-provider fallback now filters by expected sport and exact canonical participant IDs.
- Fallback returns a row only when exactly one candidate exists in the ±14-hour window. Zero or multiple candidates abstain (return `None`); no arbitrary first-row selection.

The lookup does not fuzzy-match names, change team IDs, rewrite existing matches, or infer a crosswalk.

## Regression tests

`backend/tests/test_match_lookup_identity.py` covers:
1. Exact external ID with different participants is rejected.
2. Exact external ID with matching sport and participants resolves.
3. Cross-provider fallback does not cross sport boundaries.
4. Multiple nearby same-team candidates cause abstention.
5. One unique same-sport candidate resolves.

## Compatibility and risk

- This is intentionally fail-closed. A previously accepted ambiguous record may now be skipped or surfaced as an exception for the caller's existing transaction/error policy.
- `upsert_match` and `attach_fixtures` are the production callsites found for this helper.
- The schema uniqueness key `(league, ext_id)` remains unchanged.
- No provider calls, credits, production database reads, migrations, backfills or deployment were used.

## Verification

This branch requires CI on its exact head before merge. PR #18 (historical backfill adoption guard) remains a separate review and must also pass CI before merge.
