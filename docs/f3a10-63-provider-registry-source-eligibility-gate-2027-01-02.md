# F3a.10.63 — ProviderRegistry source eligibility boundary

Date: 2027-01-02
Branch: `provider-registry-eligibility-gate`
Base: `provider-source-catalog` (PR #35 head)

## Changes

- `ProviderRegistry` accepts an injected source eligibility gate. With no gate configured, every provider source is denied.
- The gate runs for each registered provider before cache access and before any provider request, throttle delay, or provider-side budget/credit reservation.
- The resolver must return an eligible decision plus non-empty `source_id`, `catalog_version`, and `contract_revision`; incomplete audit metadata fails closed.
- Provider results written to cache carry those three provenance fields. Cache entries without them, with mismatched revisions, or whose source is no longer eligible are rejected.
- `CallResult` carries optional source provenance while preserving the existing required fields and defaults.
- A source gate exception is converted into a denial; it never triggers provider fallback.
- Health checks are external calls too. They are disabled unless a separate `health_gate` explicitly authorizes the probe.
- `ProviderSourceCatalog.registry_gate(scope_resolver)` provides a typed adapter. The scope resolver must return an exact `ProviderSourceRequest`; the catalog does not infer sport, competition, endpoint, or aliases.

## Runtime impact and activation state

The default `build_registry()` does not currently inject an approved catalog/gate. Therefore registry-managed provider calls now fail closed rather than calling providers or serving legacy cache entries. This is intentional until exact source records have passed human rights review and an explicit scope resolver is wired into the application composition root.

No provider source records are approved by this PR. This does not by itself prove any provider's legal rights. The current default is safe but means registry-managed odds/stats/injury/weather/news fetches and health probes remain unavailable until an explicit gate is configured.

## Regression coverage added

- Missing gate blocks provider calls.
- Denied source blocks provider calls.
- Denied/revoked source cannot return cached data.
- Contract/catalog revision changes force a refetch rather than serving old cache.
- Cache provenance metadata is required.
- Health checks are skipped without explicit health authorization.
- Catalog gate returns exact source provenance and rejects malformed/substituted scope.
- Existing fallback, TTL, serialization, normalization and cache-write error tests remain in the suite.

## Explicit non-actions

No provider/API calls, credentials, credit/request-budget consumption, data imports, database/Neon writes, migrations, backfills, model activation, deployment, Cloudflare changes, production activation, or merges were performed.

## Validation status

Code and regression tests authored. CI and test execution status pending. No live provider test was run.
