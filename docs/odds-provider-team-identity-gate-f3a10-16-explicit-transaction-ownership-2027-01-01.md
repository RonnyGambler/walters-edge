# F3a.10.16 — explicit transaction ownership for ingestion stages

Date: 2027-01-01  
Branch: `staging/p0-security`  
Scope: opt-in deferred commits for legacy ingestion functions and task-level rollback regressions.

## Policy implemented

Three legacy ingestion functions now expose a keyword-only `commit: bool = True` parameter:

- `pipeline.ingest_odds(db, hours=None, *, commit=True)`
- `pipeline.ingest_results(db, bootstrap=False, *, commit=True)`
- `pipeline.attach_fixtures(db, *, commit=True)`

Default behavior remains unchanged for direct/legacy callers: each function commits before returning. Passing `commit=False` leaves the transaction open for the caller to commit or roll back. The functions do not open or close sessions and do not change provider request behavior.

## Task ownership changes

Task wrappers now defer these ingestion commits to the enclosing `session_scope()`:

- `refresh_live_odds()`: odds ingestion uses `commit=False`; the decision pipeline remains responsible for its own downstream batch commits.
- `refresh_prematch_odds()`: odds ingestion and fixture attachment both use `commit=False`; the subsequent team-stat stage or enclosing session controls persistence. A failure before the next commit now rolls back both ingestion stages together.
- `recalculate_ratings_and_top5()`: result ingestion uses `commit=False`; a failure during settlement before its commit rolls back the uncommitted result batch.
- `bootstrap()`: result ingestion uses `commit=False`; ratings recomputation remains the next explicit commit boundary.

This is deliberately incremental. Other pipeline functions still own commits, and the task workflows are not yet globally atomic. In particular, `refresh_team_stats`, `settle_predictions`, `recompute_ratings`, `run_all`, and Top 5 generation retain their existing transaction behavior.

## Regression coverage

Updated the three task-level lifecycle tests to assert rollback instead of the previously characterized partial durability:

1. Bootstrap: result rows and teams are absent after ratings stage failure.
2. Prematch: fixture/team identity rows are absent after team-stat stage failure; odds and fixture ingestion are both deferred.
3. Daily ratings: result rows are absent after settlement stage failure.

Existing direct-call tests still exercise default `commit=True` behavior for `ingest_results()` and `attach_fixtures()`, preserving standalone compatibility. Existing failure-before-commit tests continue to verify rollback.

## Files and commits

- Runtime API: `backend/app/pipeline.py` — commit `28069dc5e143e64d9d83f1771a47b7d5e34cccb4`
- Task call sites: `backend/app/tasks.py` — commit `8bab0c09bc872f71af962ddb360a4c1042589ade`
- Regression tests: `backend/tests/test_legacy_session_lifecycle.py` — commit `d33201b1092b1fe8291be11d3a78318aca7eb51a`

## Validation

- Exact test SHA: `d33201b1092b1fe8291be11d3a78318aca7eb51a`
- GitHub Actions workflow #1282, run `53154638413`: in progress at document authoring time.
- No CI pass is claimed until the run completes for this exact SHA.
- No schema/migration changes, provider calls, API credits, backfills, shared database writes, Cloudflare changes, merges, or deployments.
