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

The previous workflow #1300 failed because the batch-checkpoint test inserted a duplicate prediction identity. After that correction, workflow #1302 exposed two test issues: SQLite's SAVEPOINT test had not explicitly opened its outer DBAPI transaction, and an older SOC savepoint test still expected the now-removed round-cache write. Both expectations are corrected: the rollback test explicitly issues BEGIN, and the legacy savepoint test asserts that no round-cache write occurs. A fresh CI run is required for the resulting exact test SHA.

No provider calls, backfills, paid credits, live model activation, stake
changes, merges, deployments, main-branch edits, or Cloudflare changes were
performed.
