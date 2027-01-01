# F3a.10.10 — fixture-scoped SAVEPOINT implementation

Date: 2027-01-01

## Scope

Implements the narrow correction identified in F3a.10.8 and F3a.10.9.
The change is limited to the Soccer live-sync transaction boundary.

## Runtime change

In `backend/app/engine/pipeline.py::Data._soc_sync`, each call to
`historical_backfill._upsert_fixture` now runs inside
`self.db.begin_nested()`.

- A late team identity conflict rolls back the writes made by that fixture.
- The outer Session remains available for subsequent provider fixtures.
- The round-cache write occurs only after the SAVEPOINT succeeds.
- The existing per-fixture rejection handling remains in place for
  `KeyError`, `TypeError`, and `ValueError`.
- No provider calls, schema changes, migrations, or backfills were added.

## Regression test

Added
`backend/tests/test_soc_sync_fixture_savepoint.py::test_soc_sync_savepoint_discards_partial_rejected_fixture_and_keeps_next_valid`.

The offline SQLite test presents:
1. A fixture whose new home team is flushed before its away team conflicts
   with an existing canonical team ID.
2. A later valid fixture that should persist.

Assertions require that the rejected fixture leaves no partial home team or
Match, the valid fixture persists, and cache is written only for the valid
fixture. The outer transaction is committed after both fixtures.

## Validation status

- The test is written.
- The SAVEPOINT runtime change is written.
- Full CI for the final combined code SHA is pending; no pass is claimed yet.
- The earlier F3a.10.7 writer-characterization suite passed workflow #1271
  on code commit `77a6f2108370d5b9e83325e3f97958d0fdd56bc7`.
- The current PR remains draft and unmerged.

## Boundaries

This change does not connect the shadow observer, persist decision events,
certify crosswalks, change legacy `_link_api_team` behavior, or alter
historical backfill execution. The transaction lifecycle of
`ingest_results` and `attach_fixtures` still needs call-chain tests before
identity enforcement is introduced.
