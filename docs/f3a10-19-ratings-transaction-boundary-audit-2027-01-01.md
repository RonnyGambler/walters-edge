# F3a.10.19 — ratings transaction boundary audit (2027-01-01)

## Scope

Read-only audit of `backend/app/pipeline.py::recompute_ratings`, its known task callsites in `backend/app/tasks.py`, and the HFA cache write. No runtime code, schema, migrations, provider integrations, or model behavior changed in this audit.

## Findings

- `recompute_ratings(db)` reads completed matches from the prior 420 days, calculates sport-specific power ratings through `ENGINE.power_ratings`, merges `RatingRec` rows, and logs the result.
- It writes `hfa:{sport}` to the application cache inside the function, then calls `db.commit()`.
- The daily `recalculate_ratings_and_top5()` task calls it after result ingestion/settlement and before `run_all(db)` and Top 5 generation.
- `bootstrap()` calls it after result ingestion and before leaving its database session.
- `session_scope()` commits on normal exit and rolls back on exception. The internal ratings commit is therefore an explicit intermediate transaction boundary in both tasks, not merely a redundant duplicate of the context-manager commit.
- The HFA cache is not enlisted in the SQLAlchemy transaction. A naive `commit=False` conversion would allow cache state to advance even if the caller later rolled back the database transaction.

## Decision

Keep the current internal commit boundary for `recompute_ratings` for now. Do not mechanically add `commit=False` or pass it from the daily/bootstrap tasks until cache publication is made transaction-aware.

A safe future refactor must choose and test one of these patterns:
1. Return the computed HFA cache payloads to the caller and publish them only after the caller's successful outer commit; or
2. Use a durable after-commit/outbox mechanism with retry/reconciliation; or
3. Explicitly invalidate cache on rollback and prove readers safely fall back to committed database state.

The chosen design must preserve current legacy behavior and the intended intermediate commit boundary, avoid publishing uncommitted values, and include SQL rollback plus cache-publication regression tests. It must also account for partial per-sport processing and cache write failures.

## Verification and boundaries

- Source audit only; no runtime change was made, so no new CI run is claimed for this documentation commit.
- F3a.10.18 CI remains independently verified successful on test SHA `2e3d9312106dbc0772b5b6d704de0930017d0748` (workflow #1290).
- No provider calls, paid credits, backfills, migrations, model activation, stakes, merge, deployment, main-branch edits, or Cloudflare changes.
