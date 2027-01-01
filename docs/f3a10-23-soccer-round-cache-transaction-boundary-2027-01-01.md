# F3a.10.23 — SOC round-cache transaction boundary

Date: 2027-01-01

## Scope

Audit the `round:{league}:{fixture_id}` cache write performed by
`Data._soc_sync()`, identify readers, and decide whether it needs deferred
post-commit publication.

## Findings

- Repository-wide code search found one writer: the live SOC fixture sync in
  `backend/app/engine/pipeline.py`. No backend, frontend, or documentation
  consumer reads this exact cache key.
- The canonical fixture record already persists provider fixture identity and
  league association. The cache value duplicated the provider's league-round
  label, but no current execution path consumes it.
- `cache.set_json()` is not transactionally coupled to the caller's SQLAlchemy
  session. With Redis configured it writes to Redis; without Redis it opens an
  independent `SessionLocal`, commits `kv_cache`, and also updates process
  memory in a `finally` block. A caller rollback therefore cannot retract the
  cache publication.
- The prior savepoint protected the fixture SQL upsert, not the outer caller
  transaction. Publishing immediately after that savepoint could expose a
  round value for a fixture whose outer transaction later rolls back.

## Decision and implementation

Removed the unused per-fixture `round:{league}:{fixture_id}` cache write.
This is safer and smaller than introducing a deferred-publication queue for a
key with no readers. The competition resolver's separate cache interface
remains unchanged; it serves league identity resolution and is not the
fixture-round cache audited here.

The canonical fixture database write remains inside its existing savepoint and
caller-owned outer transaction. No model, migration, schema, API or provider
behaviour was changed.

## Regression coverage

- Added a test that runs SOC fixture sync, rolls back the outer SQLAlchemy
  transaction, and verifies both that the fixture row is rolled back and that
  no round-cache publication occurred.
- Corrected the F3a.10.22 batch-checkpoint test: the prior version inserted the
  same unique `(match_id, market)` prediction in both sport batches, causing
  an unrelated SQLite uniqueness failure before the intended second-commit
  failure. The test now persists the row only in the first batch and exercises
  the intended checkpoint assertion.

## CI and boundaries

The previous workflow #1300 failed because the batch-checkpoint test inserted a duplicate prediction identity. After that correction, workflow #1302 exposed two test issues: SQLite's SAVEPOINT test had not explicitly opened its outer DBAPI transaction, and an older SOC savepoint test still expected the now-removed round-cache write. Both expectations are corrected: the rollback test explicitly issues BEGIN, and the legacy savepoint test asserts that no round-cache write occurs. Workflow #1303 (run `53161963048`, test SHA `c76ab75f...`) and #1304 (run `53161968079`, test SHA `af92cd23...`) both completed with 1,047 passed and one failure in the new rollback test. The failure showed the test still omitted the explicit DBAPI `BEGIN` before `_soc_sync()`; the explicit BEGIN in the separate canonical-identity test did not cover this rollback test. The rollback test now begins the outer DBAPI transaction before invoking the sync. Workflow validation must be repeated on the new exact test commit `e8ff096c2e9b9e868e3f980547162144e5585d2e`; no success is claimed yet.

No provider calls, backfills, paid credits, live model activation, stake
changes, merges, deployments, main-branch edits, or Cloudflare changes were
performed.
