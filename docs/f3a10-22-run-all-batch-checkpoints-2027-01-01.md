# F3a.10.22 — run_all batch checkpoints and fixture isolation

Date: 2027-01-01  
Branch: `staging/p0-security`

## Scope

Audit the transaction behavior of `engine.pipeline.run_pipeline()`, `run_all()`, and the scheduled callers that invoke them. The goal is to characterize the current commit and SAVEPOINT policy before considering any change.

## Verified runtime behavior

### Fixture boundary

- `run_pipeline()` opens one SQLAlchemy nested transaction (SAVEPOINT) per fixture when a DB session is available either as `db` or `data.db`.
- Prediction processing and persistence run inside that SAVEPOINT.
- A fixture exception rolls back that fixture's nested transaction, logs `pipeline_fixture_failed`, and allows the loop to continue.
- Successful fixture SAVEPOINTs are released and remain pending in the outer transaction until the batch commit.
- Existing SQLite regression coverage proves that a failed fixture's partial ModelPrediction insert is rolled back while a prior successful fixture remains available for the caller's commit.

### Sport/day batch boundary

- `run_all(db, days=(0, 1))` iterates each configured sport for each requested day in `W.ORDER`.
- It calls `db.commit()` once after every sport/day batch, including a batch with no returned predictions.
- A commit exception propagates and stops subsequent batches. Earlier successful sport/day commits are already durable; the currently failing transaction is left for the session owner to roll back.
- This is a deliberate checkpoint policy, distinct from the fixture SAVEPOINT policy. It is not equivalent to one all-or-nothing transaction across all days and sports.

### Scheduled callers

- `run_pipeline_job()` calls `run_all()` inside `session_scope()`.
- `_decide()` calls `run_all()` from live odds, prematch, injuries, news and weather task scopes.
- Because `run_all()` commits internally, the surrounding `session_scope()` does not make the complete multi-sport pipeline atomic. It only commits any remaining active work at successful exit or rolls back the active transaction on an escaping error.
- This is consistent with the earlier staged-commit inventory: downstream failure does not undo already committed sport/day batches.

## Regression coverage added

Three tests were added to `backend/tests/test_pipeline_transactions.py`:

1. Empty batches still establish one commit checkpoint per sport/day, and the order follows `W.ORDER`.
2. A failing batch commit propagates immediately and prevents subsequent sport/day batches from running.
3. An SQLite integration test proves a previously committed sport batch remains durable when the following sport batch fails and the caller rolls back the active transaction.

The existing fixture-isolation test continues to cover rollback of a partial failed fixture without losing a prior successful fixture.

## Important limitations / follow-up

- The SAVEPOINT guarantee requires a real transaction-capable session. If a caller supplies a custom `data` object without `db` and omits the `db` argument, `run_pipeline()` uses `nullcontext()`; it cannot roll back partial custom-writer side effects. This fallback is retained for compatibility and should be made explicit in any future API contract.
- `Data._soc_sync()` writes `round:{league}:{fixture_id}` cache entries after each fixture SAVEPOINT is released but before the outer SQL transaction is necessarily committed. A later outer rollback/commit failure could leave cache metadata ahead of durable SQL state. This cache side effect needs a separate post-commit publication design and consumer audit; it is not changed in this block.
- The per-sport/day commits are preserved. Removing them or replacing them with a single transaction would change failure-recovery semantics and must be justified with explicit task-level requirements and tests.
- No runtime changes, schema changes, migrations, provider calls, backfills, credits, shared database writes, Cloudflare changes, merges or deployments were made.

## Validation

- Latest test commit: `ac771ade0b45ab10be2881f32a04de9e0fc2c3a4`.
- Tests are written; GitHub Actions for this exact SHA must complete before the block is marked CI-verified.
