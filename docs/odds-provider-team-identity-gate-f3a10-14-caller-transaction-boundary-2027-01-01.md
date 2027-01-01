# F3a.10.14 — caller-level transaction boundary and bootstrap regression test

Date: 2027-01-01  
Branch: `staging/p0-security`  
Scope: offline transaction characterization only; no runtime changes.

## Source inspection

Reviewed the actual task wrappers in `backend/app/tasks.py`, session ownership in `backend/app/db.py`, scheduler delegation in `backend/app/scheduler.py`, and cron background dispatch in `backend/app/api/cron.py`.

- `session_scope()` commits on normal exit and rolls back the currently active transaction when an exception escapes.
- `tasks.bootstrap()` runs `pipeline.ingest_results(..., bootstrap=True)` inside `session_scope()`, then runs rating recomputation. `ingest_results()` itself commits before returning.
- The `_guard` decorator catches exceptions outside the task body, marks task failure, and does not re-raise. This is an operational behavior that must be accounted for in tests and observability.
- Therefore, if rating recomputation fails after `ingest_results()` commits, the session-scope rollback cannot undo the already committed result/team writes. Bootstrap aborts before its subsequent refresh calls.
- `refresh_prematch_odds()` invokes `ingest_odds()` and `attach_fixtures()` inside one `session_scope()`; both pipeline functions currently commit internally. This creates multiple durable transaction boundaries inside one task.
- The cron router dispatches task functions as background tasks; Celery registers the same task functions through scheduler wrappers. Neither changes the internal commit semantics.

## Test added

Extended `backend/tests/test_legacy_session_lifecycle.py` with an eighth SQLite-only test:

- Runs the actual `tasks.bootstrap()` wrapper.
- Uses fake local Odds/API-Football clients; no network or provider access.
- Forces rating recomputation to fail after the real `ingest_results()` has completed its internal commit.
- Verifies the final result and both team rows remain persisted, while the task guard records a failed bootstrap task.

The existing seven tests continue to characterize normal session commit/rollback, inner commits, and both legacy ingestion methods. Total test cases written in this file: 8. Execution status is not claimed until local or CI output for the exact SHA is available.

## Implications

1. A task-level `session_scope()` is not an all-or-nothing boundary while called pipeline functions commit internally.
2. `_guard` converts task exceptions into logged/marked failures; callers should not assume the exception propagates to cron/Celery.
3. A safe future refactor needs an explicit transaction owner. Before moving commits, enumerate every caller and determine whether the pipeline function is also invoked independently.
4. Do not remove commits mechanically: direct callers may rely on current durability semantics.
5. Per-fixture SAVEPOINTs remain appropriate for recoverable fixture-level validation conflicts; database exceptions must still propagate and roll back the owning transaction.

## Validation and restrictions

- Runtime changes: none.
- Schema/migrations: none.
- Provider calls, API credits, backfills: none.
- Shared database writes: none.
- Cloudflare, merge, deployment: none.
- GitHub Actions: no workflow run/status was visible for the current branch HEAD at the time of this document. The backend workflow is path-filtered and the test file is within its `backend/**` trigger; absence of a visible run is reported as pending, not as a pass.


## CI result

GitHub Actions workflow `Backend P0 tests`, run #1278 (`53152877206`), executed against the test commit `bca4872a0ece108e6ef8541357b4610d259fa759`.

- Workflow conclusion: success.
- PostgreSQL service initialization: success.
- Dependency installation: success.
- Alembic migrations: success.
- Ledger validation: success.
- Backend + ledger test command: success.
- Test summary: **1021 passed, 17 warnings, 35 subtests passed**.
- The eight tests in `test_legacy_session_lifecycle.py` were included in that full suite.

The warnings are recorded, not silently treated as failures. PostgreSQL log lines showing rejected mutations and duplicate-key violations are expected by append-only/uniqueness regression tests; the workflow and test command completed successfully.
