# F3a.10.43 — atomic canonical Soccer fixture upsert

Date: 2027-01-01

## Audit

F3a.10.42 correctly made ambiguous Soccer names raise instead of creating another canonical Team. The remaining boundary was the sequential participant resolution in `upsert_match()`: the home team could be newly added and flushed before resolution of the away team raised an ambiguity error.

Production callers currently run through task-level `session_scope()`, which rolls back on propagated exceptions. That protected the scheduled batch, but the helper itself did not guarantee fixture-level atomicity if a caller caught the exception or reused the session.

## Change

Wrap both participant resolutions, canonical match lookup/creation, and final flush in one SQLAlchemy SAVEPOINT. A failed second-team resolution now rolls back a first-team insert from the same upsert while preserving earlier caller-owned work outside the SAVEPOINT.

The outer transaction remains owned by the caller. This change does not commit the session, alter batch commit policy, or add provider calls.

## Regression test

A SQLite test seeds two Soccer labels that normalize to an ambiguous identity, attempts an upsert with a genuinely new home team and ambiguous away team, and verifies the newly added home team is absent after the SAVEPOINT rolls back.

## Scope and safety

- No schema or migration changes.
- No external database reads, provider calls, or credits.
- No backfill, deployment, or Cloudflare changes.
- Existing task-level rollback remains in place; the SAVEPOINT adds fixture-level atomicity to the helper.

## SQLite transaction-mode follow-up

The first CI run exposed SQLite's legacy transaction behavior: a SAVEPOINT can become the outermost DBAPI transaction when no explicit transaction has started. Releasing that SAVEPOINT then makes its writes survive a later caller rollback. Before opening the fixture SAVEPOINT, the upsert now ensures SQLite has a real outer DBAPI transaction. PostgreSQL and other dialects retain the normal SQLAlchemy nested-transaction path.

Regression evidence: the first CI run failed four existing caller-rollback tests (result ingestion, bootstrap, daily ratings, and deferred odds). The follow-up CI must show those tests restored as well as the new ambiguous-identity rollback test.
