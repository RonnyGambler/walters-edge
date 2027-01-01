# F3a.10.20 — ratings HFA cache publication boundary (2027-01-01)

## Problem

`recompute_ratings()` previously wrote each `hfa:{sport}` value to cache before calling `db.commit()`. This was unsafe for caller-owned transactions. When Redis is disabled, `cache.set_json()` persists through `_db_set()`, which opens an independent SQLAlchemy session and commits separately. With Redis enabled, the write is also external to the caller's SQL transaction.

## Implementation

- Added keyword-only `commit: bool = True` to `recompute_ratings()`; the legacy default remains commit-owning.
- The function now collects HFA values by sport while updating `RatingRec`.
- With the legacy default, it commits first and then publishes HFA values through `publish_rating_hfa()`.
- With `commit=False`, it neither commits nor publishes cache values and returns the computed HFA mapping to the caller.
- Updated the daily ratings/Top 5 task and bootstrap task to call with `commit=False`, then publish only after leaving `session_scope()` successfully.
- If the task's transaction raises and rolls back, the publication statement is never reached.

## Regression coverage added

- Caller-owned mode does not commit or publish.
- Legacy default commits before cache publication.
- Explicit publication writes one key per sport.
- Bootstrap publishes only after its session scope exits.
- Daily ratings task publishes only after its session scope exits.
- Bootstrap rollback does not publish.

Tests use mocked database/engine boundaries and do not call external sports providers, consume credits, or perform backfills.

## Scope and remaining consideration

Cache publication occurs after the owning transaction completes. A cache backend failure is still handled by the existing cache layer (logged and memory fallback); this change does not introduce a durable outbox or guarantee cross-process cache repair. The cache values have a 14-day TTL and can be recomputed by the normal ratings task. If future consumers require stronger delivery guarantees, an outbox/reconciliation design should be assessed separately.

## Verification

- Runtime and regression-test changes are committed on `staging/p0-security`.
- GitHub Actions for the exact final test SHA must be checked before marking this block CI-approved.
- No merge, deployment, main-branch changes, Cloudflare changes, provider calls, paid credits, backfills, migrations, or model/stake activation.
