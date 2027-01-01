# F3a.10.37 — fail-closed historical fixture adoption

**Date:** 2027-01-01  
**Branch:** `identity-crosswalk-fixture-adoption-guard`

## Audit finding

The historical API-Football backfill looked up an existing row by `(league, ext_id)`. It rejected an incompatible sport or a conflicting non-null `fixture_id`, but if the row had `fixture_id IS NULL`, it could proceed to replace its home/away canonical team references with the teams resolved from the incoming provider IDs.

That means a matching external label alone could have caused an existing canonical match to be reassigned to different participants. This is not acceptable identity evidence.

## Runtime correction

`backend/app/engine/historical_backfill.py::_upsert_fixture` now resolves the incoming API-Football home and away IDs using the existing strict Soccer team resolver, then compares the resulting canonical team IDs with the existing match row.

- If both participant IDs match, the existing row may still be updated for legitimate schedule/result corrections.
- If either participant differs, the operation raises an identity conflict.
- It does not rewrite the existing match participants or silently merge the records.
- The caller's fixture-level savepoint/transaction boundary is responsible for rolling back any team-link work performed while resolving the fixture.

This is a conservative guard, not a substitute for the future provider-scoped crosswalk. It intentionally does not infer identity from names, timestamps or provider-ID coincidence.

## Regression tests

`backend/tests/test_historical_fixture_identity.py` adds SQLite tests for:

1. Existing `af-9001` row with different canonical participants: reject and roll back.
2. Existing row with matching canonical participants and revised kickoff: accept the schedule correction.

No external provider calls, credentials, credits, production reads, data repair, migration or backfill were used.

## Remaining risks / follow-up

- The legacy `backend/app/pipeline.py::find_match` still uses `(league, ext_id)` as its first lookup and a home/away/time fallback without an explicit sport predicate. This should be audited separately with caller-specific tests before any schema or behavior change.
- The unique key on `matches` remains `(league, ext_id)`; do not change it until all writers, legacy identifiers and existing rows are inventoried.
- The pure identity resolver remains disconnected from production matching and odds ingestion.
- No real historical data has yet been inspected; the read-only SQL audit plan in F3a.10.36 remains unexecuted.

## Verification status

Implementation and tests are committed to the review branch. CI must pass on the exact final PR head before merge.
