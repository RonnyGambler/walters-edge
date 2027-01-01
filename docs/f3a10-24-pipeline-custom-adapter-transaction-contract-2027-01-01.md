# F3a.10.24 — pipeline callers and custom adapter transaction contract

Date: 2027-01-01

## Scope

Audit callers of `run_pipeline()`, production construction of `Data`, and
transaction ownership when a caller supplies a custom data adapter.

## Findings

- The production path constructs `Data(db)` inside `run_pipeline()` when no
  adapter is supplied. The scheduled `run_all(db)` path calls
  `run_pipeline(..., db=db)` for each sport/day batch.
- A supplied adapter can still be SQLAlchemy-session-backed without the caller
  passing `db` separately. `run_pipeline()` resolves its transaction session
  as `db or getattr(data, "db", None)`; this path must retain per-fixture
  SAVEPOINT isolation.
- Existing lightweight/custom adapters without a `db` attribute are supported
  for compatibility. In that case the pipeline uses `nullcontext()`. The
  pipeline cannot roll back partial writes performed by such an adapter when
  its `store()` method raises. This is not an atomic SQL transaction and must
  not be described as one.
- Repository call-site search found the production orchestration path in
  `run_all()`; the other direct custom-adapter uses are tests. No additional
  production caller was found that constructs a custom `Data` adapter.

## Change

Added a regression test that calls `run_pipeline(data=adapter)` without
passing `db=`, where the adapter exposes `adapter.db`. The adapter writes
one prediction and then raises after a partial write for the second fixture.
The expected result is that the second fixture's SAVEPOINT is rolled back,
while the first fixture's successful write remains.

No runtime behavior was changed: the existing transaction-session discovery
already supports this case. The test protects that contract against accidental
regression.

## Boundaries and follow-up

- Session-backed adapters receive fixture-level SAVEPOINT isolation.
- Adapters without a SQLAlchemy session retain legacy non-transactional
  behavior; their own implementation is responsible for atomic writes.
- A future adapter protocol may make transaction capability explicit, but
  introducing a new mandatory interface now would break compatible test and
  integration adapters without evidence that the runtime needs it.

No schema, migration, provider, model, cache, stake, or prediction semantics
were changed. No provider calls, backfills, paid credits, merges, deployments,
main-branch edits, or Cloudflare changes were performed.

## Validation

The new regression test is committed separately so CI can validate the exact
test SHA. Approval is pending until the corresponding GitHub Actions run
completes successfully.
