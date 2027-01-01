# F3a.10.26 — provider registry exception boundaries

Date: 2027-01-01

## Audit findings

- `SourceError` is currently a single exception type for unavailable,
  malformed, or unsuccessful data sources. It does not distinguish timeout,
  rate limit, authentication/configuration, invalid response, or exhausted
  budget.
- Provider adapters are expected to raise `SourceError` for expected provider
  failures, but the registry intentionally catches broader exceptions around
  `p.get()` so one broken provider can fall through to another provider or
  valid cache.
- The previous `try` block also covered registry-owned health-state and cache
  writes. A local persistence failure could therefore be mislabeled as a
  provider failure and trigger an unnecessary secondary provider request.
- Some legacy HTTP-client paths return `None` for transport/HTTP errors, while
  the normalized provider interface raises `SourceError`. A complete typed
  taxonomy needs a separate adapter-by-adapter migration; it must not infer
  retryability from exception text.

## Change

The registry now limits its provider-fallback exception boundary to throttling,
provider execution, and normalized response validation. SQLAlchemy errors
raised in that boundary propagate. After a provider succeeds, registry health
and cache persistence execute outside the provider-fallback handler. Failures
in those local persistence operations now propagate and do not invoke another
provider.

This preserves primary-to-secondary fallback for provider failures while
separating local infrastructure failures from remote provider failures.

## Regression coverage

Added two tests to `backend/tests/test_v2.py`:

1. A registry cache write failure propagates and does not call the secondary
   provider.
2. A registry health-state write failure propagates and does not call the
   secondary provider.

Existing tests continue to cover provider fallback, invalid/empty normalized
responses, fresh-cache behavior, stale-cache rejection, and legacy DTO cache
decoding.

## Remaining design boundary

This block does not yet add a public typed taxonomy for transient provider
failures (timeouts, 429, 5xx), permanent/configuration failures (auth, missing
keys, exhausted budget), and invalid provider payloads. Current `SourceError`
callers and legacy HTTP clients must be inventoried before such a migration.
No retry policy or provider budget behavior is changed here.

## F3a.10.22 CI reconciliation

The initial #1300 failure was caused by its batch-checkpoint regression test
writing the same unique `(match_id, market)` prediction in two batches. The
test was corrected to write only in the first SOC batch. The corrected test
is included in the later full-suite run #1305, which passed for exact test SHA
`e8ff096c2e9b9e868e3f980547162144e5585d2e`. This closes the earlier CI
reconciliation without rewriting or discarding the original failed run.

## Scope and safety

No schema, migration, model, calibration, stake, prediction formula, frontend,
provider API call, backfill, or paid credit behavior was changed. No main
branch edit, merge, deployment, or Cloudflare change was performed.
