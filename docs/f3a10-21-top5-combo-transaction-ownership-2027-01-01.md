# F3a.10.21 — Top5 and combo transaction ownership

Date: 2027-01-01  
Branch: `staging/p0-security`

## Scope

This block audits the remaining scheduled persistence boundaries after the ratings/HFA change. It covers Top5 history generation and combo history storage. It does not change the deliberate per-sport/per-day checkpoints in `engine.pipeline.run_all()`; those remain a separate batch-boundary decision.

## Findings

- `api.top5.generate_and_store()` previously committed once per date and immediately published a Redis/WebSocket update. This is safe for the legacy standalone caller, but prevents a scheduled task from owning the surrounding transaction.
- `api.combo.store_combo()` committed internally even when invoked inside `tasks.regenerate_combo()`'s `session_scope()`.
- `engine.pipeline.run_all()` intentionally commits per sport/day after fixture-level SAVEPOINT handling. This preserves successful batch checkpoints and is not mechanically converted into one transaction here.

## Changes

- Added keyword-only `commit=True` to `generate_and_store()`. The default preserves per-day legacy commits and publishes each update only after its corresponding commit.
- With `commit=False`, Top5 rows are flushed but not committed and no notifications are published. The caller publishes returned versions using `publish_top5_updates()` after its transaction exits successfully.
- Added keyword-only `commit=True` to `store_combo()`; `commit=False` flushes without committing.
- Scheduled Top5 and combo tasks now pass `commit=False` and rely on `session_scope()` for transaction ownership.
- The daily ratings task also defers Top5 notifications until after its session scope exits.

## Regression coverage

Added tests for:
1. Top5 caller-owned mode: flush without commit or notification.
2. Top5 legacy mode: each per-day commit precedes its notification.
3. Combo caller-owned mode: flush without commit.
4. Scheduled Top5: notification occurs after session-scope commit.
5. Scheduled combo: caller-owned mode is selected.

## Boundaries and limitations

- No provider calls, backfills, credits, or external data refreshes were run by these tests.
- No schema or migration changes.
- No outbox was introduced; notification publication remains best-effort after commit.
- `run_all()` per-sport/day commits remain unchanged and require their own consumer/failure-semantics decision before any refactor.
- Tests are written; CI for the resulting commit must be checked before this block is marked verified.
