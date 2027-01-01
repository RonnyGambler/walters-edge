# F3a.10.25 — run_pipeline exception boundaries

Date: 2027-01-01

## Audit

- Fixture enumeration (`data.fixtures(day, sport)`) occurs before the
  per-fixture exception handler. Errors while loading/enumerating fixtures
  already propagate to the caller and stop the batch.
- Per-fixture processing and persistence run inside a SAVEPOINT when a
  SQLAlchemy session is available. Ordinary fixture-specific exceptions are
  logged and isolated; later fixtures may continue.
- The previous broad `except Exception` also swallowed SQLAlchemy ORM/database
  failures. A database outage or failed SQL operation could therefore be
  misreported as one bad fixture and the batch could continue against a
  broken session.

## Change

The per-fixture handler now re-raises `SQLAlchemyError` before its ordinary
fixture-failure logging path. This preserves SAVEPOINT rollback while
propagating database/ORM failures to the batch caller. `run_all()` therefore
stops when a batch cannot safely continue; its existing per-sport/day commit
checkpoints remain unchanged.

Ordinary non-SQLAlchemy fixture exceptions retain the existing isolation and
logging behavior. This block does not introduce a typed provider/adapter
exception taxonomy; non-SQLAlchemy failures raised inside a fixture are still
treated as fixture-scoped unless they occur during fixture enumeration. That
remaining boundary should be revisited when provider adapters expose explicit
retryable/infrastructure error types. Custom adapters without a SQLAlchemy
session remain non-transactional as documented in F3a.10.24; this change does
not claim to make their writes atomic.

## Regression coverage

Added `backend/tests/test_pipeline_exception_boundaries.py`:

1. A failure while enumerating fixtures propagates rather than returning an
   apparently successful empty batch.
2. A SQLAlchemy failure during fixture persistence propagates and prevents
   the next fixture from being attempted.

Existing fixture-level isolation tests continue to cover ordinary exceptions
and successful continuation after a failed fixture.

## Scope and safety

No schema, migration, provider, cache, model, calibration, stake, prediction,
or scheduler semantics were changed. No provider calls, backfills, paid
credits, main-branch edits, Cloudflare changes, merges, or deployments were
performed.

## Validation

The runtime change and regression tests are committed separately. GitHub
Actions validation for the exact test commit is pending.
