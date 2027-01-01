# F3a.10.15 — pipeline commit inventory and task-level regressions

Date: 2027-01-01  
Branch: `staging/p0-security`  
Scope: transaction-boundary inventory and offline regression tests; no runtime changes.

## Inventory: legacy pipeline commit sites

Inspected `backend/app/pipeline.py` at blob `1f479fdc666aff1fcfac9a1798122ef0f2f31f1d`. The file contains ten explicit `db.commit()` sites:

| Function | Line | Known caller(s) | Boundary consequence |
|---|---:|---|---|
| `ingest_odds` | 114 | `tasks.refresh_live_odds`, `tasks.refresh_prematch_odds`, `run_cycle` | Odds and match writes become durable before downstream decision stages. |
| `ingest_results` | 155 | `tasks.bootstrap`, `tasks.recalculate_ratings_and_top5` | Result/team writes survive later task-stage failures. |
| `attach_fixtures` | 183 | `tasks.refresh_prematch_odds`, `run_cycle` | Fixture/team crosswalk writes survive later xG/statistics or prediction failures. |
| `refresh_team_stats` | 218 | `tasks.refresh_prematch_odds`, `run_cycle` | Team-stat writes commit before subsequent decision stages. |
| `refresh_weather` | 248 | `tasks.refresh_weather`, `run_cycle` | Weather snapshot writes commit before task completion. |
| `refresh_injuries` | 299 | `tasks.refresh_injuries` | Injury snapshot writes commit before `_decide`. |
| `refresh_news` | 317 | `tasks.refresh_news` | News writes commit before `_decide`. |
| `recompute_ratings` | 335 | `tasks.recalculate_ratings_and_top5`, `tasks.bootstrap` | Ratings commit before the next stage. |
| `settle_predictions` | 535 | `tasks.recalculate_ratings_and_top5` | Settled prediction outcomes commit independently. |
| `predict_all` | 567 | `run_cycle` | Legacy predictions commit at the end of the prediction batch. |

The additional `backend/app/engine/pipeline.py` `run_all()` commits after each sport/day batch (line 163 at blob `e543e8be1197af9d19824cbee589c4389cf0df61`). It is called by `tasks.run_pipeline_job` and through `tasks._decide` from the live-odds, prematch-odds, injury, news, and weather jobs. Its fixture-level SAVEPOINT remains a separate, intentional isolation boundary.

Other transaction-owning writers observed:
- `api/top5.py:generate_and_store()` commits once per generated date, so today's history may persist if tomorrow's generation fails.
- `api/combo.py:store_combo()` commits the combo history row.
- `db.session_scope()` commits on normal exit and rolls back only the currently active transaction on an escaping exception.

## Task/caller findings

- `refresh_prematch_odds()` sequences odds ingestion, fixture attachment, team-stat refresh, then `_decide()`. The first three pipeline stages each own a commit. A later failure is therefore a partial task failure, not an all-or-nothing rollback.
- `recalculate_ratings_and_top5()` sequences result ingestion, prediction settlement, shadow settlement, ratings, versioned prediction run, and Top 5 generation. Several stages commit independently; Top 5 generation itself commits once per day.
- `bootstrap()` calls result ingestion and ratings inside one `session_scope()`, but both functions commit internally. It then invokes the prematch, injury, and Top 5 task wrappers. The outer scope cannot reverse earlier internal commits.
- `_guard` catches task exceptions and records failure rather than propagating them to cron/Celery. Cron background dispatch and Celery registration both invoke the same task functions and do not change these semantics.
- `run_cycle()` is a legacy pipeline function with its own staged commits; it is not the same symbol as a task wrapper. The current scheduler and cron maps dispatch task functions.

## New regression coverage

Added two SQLite-only task-level tests to `backend/tests/test_legacy_session_lifecycle.py` (10 tests total in the file):

1. `test_prematch_task_preserves_fixture_commit_when_later_stats_stage_fails`: invokes the actual guarded prematch task, allows the real `attach_fixtures()` to commit, forces the later team-stat stage to fail, and verifies fixture/team crosswalk rows remain durable while task failure is marked.
2. `test_daily_ratings_task_preserves_result_commit_when_settlement_fails`: invokes the actual guarded daily ratings task, allows real `ingest_results()` to commit, forces settlement to fail, and verifies final result/team writes remain durable while task failure is marked.

Both tests use local fake provider clients and SQLite; they make no network or provider calls.

## Decision: no mechanical commit removal

No runtime commit was moved or removed in this block. The inventory shows these functions are used both in multi-stage task wrappers and in the legacy `run_cycle()` path. A safe transaction-owner refactor needs to preserve direct-call durability or introduce explicit transaction policy at the API boundary, then test every affected caller. The current tests intentionally characterize behavior before any such change.

## Validation and restrictions

- Runtime changes: none.
- Schema/migrations: none.
- Provider calls, API credits, backfills: none.
- Shared database writes: none.
- Cloudflare, merge, deployment: none.
- Test code commit: `50beb1cc396a94d5c9be731e6271e70e88e70589`.
- CI for that exact SHA: pending at the time this document was authored; no pass is claimed here.
