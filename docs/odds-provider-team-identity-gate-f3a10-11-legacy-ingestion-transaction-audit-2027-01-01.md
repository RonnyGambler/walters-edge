# F3a.10.11 — legacy ingestion transaction lifecycle audit

Date: 2027-01-01

## Scope

Read-only audit of backend/app/pipeline.py, backend/app/tasks.py,
and backend/app/db.py on staging/p0-security.
No runtime, schema, migration, provider, or database changes.

## Confirmed transaction ownership

### Session scope

db.session_scope() commits after the caller's block returns normally.
If an exception escapes the block, it rolls back and re-raises, then closes
the Session. This is the transaction owner used by the scheduled task wrappers.

### ingest_results

- tasks.recalculate_ratings_and_top5 calls pipeline.ingest_results(db)
  inside session_scope().
- tasks.bootstrap calls pipeline.ingest_results(db, bootstrap=True)
  inside session_scope().
- ingest_results also calls db.commit() internally.
- It catches SourceError at league scope, not per fixture. Other exceptions
  escape and cause the outer session_scope to roll back the active
  transaction, although earlier internal commits cannot be undone.
- Soccer fixture writes and subsequent _link_api_team calls occur in the
  same league loop. There is no fixture-level SAVEPOINT in this legacy path.

### attach_fixtures

- tasks.refresh_prematch_odds calls pipeline.attach_fixtures(db)
  inside session_scope().
- run_cycle also calls attach_fixtures(db); its external transaction
  owner must be considered separately if this entry point is used.
- attach_fixtures commits internally after all leagues.
- It creates/resolves teams, finds matches, and calls _link_api_team
  without a fixture-level SAVEPOINT.
- It catches SourceError per league; other exceptions escape. Under
  session_scope, the active transaction is rolled back on escape. A prior
  internal commit, if already reached, remains committed.

## Identity and reader implications

- _link_api_team assigns incoming IDs to empty Team.api_id fields
  without provenance evidence. This remains an unresolved runtime risk.
- refresh_team_stats consumes Team.api_id directly for API-Football
  fixture/statistics requests.
- refresh_injuries resolves Soccer injury rows by exact
  (sport='SOC', api_id) match and fails closed when no team is found, but
  exact equality does not prove the stored mapping's provenance.
- The shadow observer is not connected to these writers or readers.

## Required next work

1. Add transaction tests for the actual task/session boundary and fixture
   failure behavior before modifying ingest_results or attach_fixtures.
2. Decide whether to remove internal commits from these pipeline functions
   and let the task/session owner commit once, or retain explicit documented
   commit boundaries. Do not change this implicitly.
3. Add per-fixture SAVEPOINTs only where a fixture-level rejection is
   intentionally recoverable; database failures must propagate.
4. Design a compatibility-safe identity enforcement path before changing
   _link_api_team or its consumers.
5. Test readers against missing, legacy-unknown, conflicting, and verified
   crosswalk states.

## Status

Audit complete; no runtime change in this gate. No observer wiring, event
persistence, crosswalk certification, backfill execution, provider calls,
Cloudflare work, merge, or deployment.