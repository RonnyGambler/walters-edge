# F3a.10.13 — legacy session lifecycle regression tests

Date: 2027-01-01  
Branch: `staging/p0-security`

## Scope

Added `backend/tests/test_legacy_session_lifecycle.py` to characterize the existing SQLAlchemy transaction contract without changing runtime code, schema, task scheduling, or provider behavior.

The five offline tests cover:

1. `session_scope()` commits when its body exits normally.
2. `session_scope()` rolls back when an exception escapes the context.
3. An explicit inner `db.commit()` is durable even if a later exception causes the surrounding `session_scope()` to call rollback.
4. `pipeline.attach_fixtures()` currently commits its writes internally; a later caller failure cannot undo that commit.
5. An exception inside `attach_fixtures()` before its internal commit escapes and lets `session_scope()` roll back the uncommitted team writes.

The fake API-Football client is local to the test. No HTTP requests, API keys, provider budget, backfills, shared database, or scheduler are used.

## Findings and transaction implications

The tests intentionally characterize current behavior rather than silently changing transaction ownership. In particular, `attach_fixtures()` has an internal commit, so its caller's outer `session_scope()` cannot provide all-or-nothing rollback across later task steps. A future refactor must decide explicitly whether the pipeline function or the task/session owner controls the transaction; that decision must preserve compatibility and be covered by tests before changing commits.

The tests do not yet cover `ingest_results()` or every `run_cycle()` caller. They do not establish that all task paths are atomic.

## Validation status

- Test cases written: 5.
- Runtime changes: 0.
- Local execution: not performed; the execution environment could not resolve `github.com` for a repository checkout.
- GitHub Actions/status for test commit `e10e94aac3bf2dc13eb9ce075bf7d60acdeca0f7`: no run/status was returned at the time of this record. Therefore these tests are **not claimed as executed or passing**.
- Merge/deploy, main changes, provider calls, credits, backfills, and Cloudflare changes: 0.

## Next gate

Obtain a workflow run for the exact test commit and inspect its test output. If the repository's API-created commit did not trigger Actions, arrange an authorized workflow execution without changing `main`. Only after a successful exact-SHA run should the tests be treated as verified. Then extend the lifecycle audit to `ingest_results()` and the `run_cycle()` caller before deciding whether internal commits should be removed or retained.
