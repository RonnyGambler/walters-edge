# F3a.10.8 — caller transaction-boundary audit

Date: 2027-01-01

## Scope

Read-only audit of transaction ownership around Soccer team-link writers. No
runtime, schema, migration, provider, backfill execution, or database changes.

## Findings

### Legacy pipeline writers

`backend/app/pipeline.py::_link_api_team` mutates the loaded Team in the
caller-provided Session and does not flush or commit itself.

- `ingest_results` invokes it for both teams and commits once after processing
  the leagues and optional historical bootstrap.
- `attach_fixtures` invokes it for both teams and commits once after processing
  the leagues.
- Both functions catch `SourceError` per league, not arbitrary identity or
  database exceptions. A non-SourceError aborts the outer function before its
  final commit; transaction cleanup is left to the session owner/caller.
- These functions can therefore leave pending ORM mutations in the Session
  after an exception. Their caller must roll back or close the Session before
  reuse. No test in this gate asserts that every scheduler/API caller does so.

### Historical page writer

`historical_backfill._upsert_fixture` flushes internally but never commits.
`sync_next_fixture_page` documents that the caller owns commit/rollback and
that fixture writes and cursor advancement share the same transaction.

- A conflict on the away team can happen after a new home team has been flushed.
- The pending home-team write is safe only if the caller rolls back the
  transaction after the exception.
- The page-level helper's contract is explicit, but the outer worker/callers
  still need a call-chain audit to prove every exception path rolls back.

### WaltersCore live sync

`backend/app/engine/pipeline.py::Data._soc_sync` calls
`_upsert_fixture` repeatedly, catches `KeyError`, `TypeError`, and
`ValueError` per fixture, then flushes at the end.

Important consequence: a caught `ValueError` from a late home/away team
identity conflict does not automatically roll back earlier flushed writes in
the same Session. If the first team was inserted before the second team
conflicted, that first team can remain pending and later be committed by the
outer pipeline transaction. This is a concrete isolation gap: catching a
fixture-level validation exception is not equivalent to rolling back that
fixture's partial writes.

The safest future fix is fixture-scoped SAVEPOINT / `Session.begin_nested()`
around each `_upsert_fixture` call, with cache side effects deferred until the
savepoint succeeds. This recommendation is design-only; no code change was
made. The savepoint must include both team upserts and the Match write, and
the error handler must distinguish expected provider-data rejection from a
database/transaction failure that should abort the batch.

## Test evidence

The F3a.10.7 characterization test
`test_upsert_fixture_requires_caller_rollback_after_late_team_conflict`
reproduces the partial first-team write and confirms an explicit rollback
removes it. This is a local SQLite characterization test, not proof that all
production callers roll back correctly.

## Required next gate

1. Add a focused regression test for `Data._soc_sync` proving that one
   fixture's late identity conflict cannot leak a partial team into a later
   commit, while a subsequent valid fixture still succeeds.
2. Audit the top-level WaltersCore Session lifecycle and scheduler/API callers
   to establish whether exceptions trigger rollback, close, or accidental
   commit.
3. Add fixture-scoped savepoint only after the test and transaction ownership
   are clear; avoid swallowing database errors or continuing on an invalid
   Session.
4. Apply equivalent call-chain tests to `ingest_results` and
   `attach_fixtures` before any runtime identity enforcement.

No observer wiring, event persistence, crosswalk certification, provider calls,
backfill execution, or Cloudflare work is included.
