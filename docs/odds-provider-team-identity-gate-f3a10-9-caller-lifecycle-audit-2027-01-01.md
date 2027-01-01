# F3a.10.9 — caller lifecycle and fixture transaction audit

Date: 2027-01-01

## Scope

Read-only continuation of F3a.10.8. Audited the concrete transaction boundaries
visible in `backend/app/engine/pipeline.py` and `backend/app/pipeline.py`.
No runtime, schema, migration, provider, backfill execution, or database changes.

## Confirmed findings

### WaltersCore live pipeline

- `Data.fixtures(day, "SOC")` invokes `Data._soc_sync(day)` before it queries
  and returns the local Match rows.
- `run_pipeline` calls `data.fixtures(...)` before entering its per-fixture
  `transaction_db.begin_nested()` block. That savepoint protects prediction
  processing and `data.store`, not the preceding Soccer synchronization.
- `Data._soc_sync` loops over provider fixtures, invokes
  `historical_backfill._upsert_fixture`, catches `KeyError`, `TypeError`,
  and `ValueError` per fixture, then flushes the Session after the loop.
- Therefore the existing per-prediction savepoint cannot isolate partial writes
  created by a rejected provider fixture in `_soc_sync`.
- `run_all` commits after `run_pipeline` returns for each sport/day. A
  partial team write left pending by a caught fixture-level ValueError can
  therefore be included in that later commit.
- The final `self.db.flush()` in `_soc_sync` does not create a rollback
  boundary and does not undo earlier writes.

### Legacy ingestion callsites

- `ingest_results` calls `upsert_match` and then `_link_api_team` for both
  teams. It commits after processing all leagues. It catches `SourceError`
  per league, not arbitrary identity or database exceptions.
- `attach_fixtures` calls `team_for`, `find_match`, and
  `_link_api_team` for each provider fixture, then commits after all leagues.
  It also catches `SourceError` only.
- An unexpected exception exits these functions before their final commit.
  The inspected functions do not themselves roll back. Correct cleanup depends
  on the external Session owner/caller; that full scheduler/API lifecycle is
  not certified by this gate.
- Both legacy writers still assign an incoming API-Football ID when the
  existing `Team.api_id` is empty. The shadow observer is not connected and
  does not enforce these writes.

## Required correction

For `Data._soc_sync`, put each `_upsert_fixture` operation inside a
fixture-scoped `Session.begin_nested()` savepoint. Move the round-cache write
outside the savepoint and perform it only after the fixture savepoint succeeds.
Keep expected provider-data rejection isolated per fixture, but do not convert
database/transaction failures into ordinary rejected-fixture warnings.

Before changing runtime:

1. Add a regression test with two fixtures: the first creates a home team and
   then conflicts on the away team; the second is valid.
2. Assert that the rejected fixture leaves no partial home team or Match, while
   the valid fixture persists.
3. Assert the Session remains usable and that the outer transaction can commit.
4. Run the exact changed SHA through the complete PostgreSQL CI workflow.

## Status

This gate is an audit only. The savepoint fix is not implemented here.
No observer wiring, event persistence, crosswalk certification, provider calls,
backfill execution, Cloudflare work, merge, or deployment is included.
