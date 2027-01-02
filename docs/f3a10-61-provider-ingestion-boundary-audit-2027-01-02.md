# F3a.10.61 — Provider-ingestion boundary audit

Date: 2027-01-02
Branch: `provider-ingestion-boundary-audit`
Base: `staging/p0-security`

## Purpose

Audit every currently visible provider execution boundary before wiring the fail-closed source eligibility contract (F3a.10.60) into runtime. This is a read-only architecture audit; it deliberately does not enable, disable, or call any provider.

## Confirmed runtime paths

### 1. Registry-managed odds adapters

- `backend/app/providers/registry.py` exposes `ProviderRegistry.call(category, **params)`.
- `backend/app/providers/__init__.py` registers `TheOddsApi` and `OddsApiIo` under `odds`.
- `ProviderRegistry.call` currently checks cache first, then iterates configured providers and calls `p.get(**params)`. There is no source-contract lookup or eligibility check before either returning cached data or executing a provider.
- Cached records retain a provider name, but cache acceptance is based on age and normalized response validity, not the current rights/approval state of that provider.
- The cache key is category plus request params; it does not bind the cache entry to a source-contract revision or eligibility decision.
- `TheOddsApi.fetch` in `backend/app/providers/odds/the_odds_api.py` calls the shared credit reservation before making the odds request. Therefore the correct future gate must run before `fetch`, not after it.
- `OddsApiIo.fetch` in `backend/app/providers/odds/odds_api_io.py` requests events and currently returns calendar-only rows; its odds response schema is explicitly unverified in the adapter docstring.

### 2. Registry health checks

- `ProviderRegistry.health` invokes `health_check()` for every configured provider without an eligibility decision.
- `TheOddsApi.health_check` calls the provider's `sports` endpoint; `OddsApiIo.health_check` calls its `sports` endpoint.
- `ApiFootballStats.health_check` calls the API-Football `status` endpoint directly through `backend/app/providers/stats/api_football.py`.
- Health checks are external provider execution too. Future policy must explicitly distinguish a no-cost/public health probe from data access, but must not assume every endpoint is free or outside source terms.

### 3. Direct Soccer ingestion path outside the registry

- `backend/app/engine/pipeline.py` constructs `Data` and its `ApiFootballClient`.
- `Data._soc_sync` calls `self.af.leagues(...)` and `self.af.fixtures(day)` directly, then persists fixtures through `_upsert_fixture`.
- The called client is backed by `backend/app/ingest/api_football.py`; `ApiFootball._get` and `_get_page` make direct HTTP requests after key and shared daily-budget checks.
- This path is not mediated by `ProviderRegistry.call`. A gate added only to the registry would therefore leave live Soccer fixture ingestion outside the source-eligibility boundary.
- `Data._soc_sync` uses `resolve_all` for competition lookup and then processes fixture payloads. Eligibility must be checked before these external reads; persistence transaction guards do not replace source approval.

### 4. Other direct source surfaces

- `backend/app/engine/pipeline.py` constructs `OpenMeteoClient` and obtains optional weather context directly via `geocode` and `at`. This is not betting-stat evidence, but it is still external source data and needs a scoped policy if persisted or displayed.
- The pipeline also reads injury and player context from local database tables; the audit did not establish all upstream writers for those tables. Their source adapters must be traced separately before claiming complete coverage.
- The default provider registry includes stats, injury, weather and news adapters. This audit does not establish that all are currently called in production; registration is not proof of execution.

## Required runtime design before integration

1. **One authoritative source catalog**: immutable/versioned records keyed by stable `source_id`, with explicit sport and competition scope, provider identity namespace, endpoint/data category, intended uses, rights evidence, territory, review timestamp, event/availability-time semantics, correction policy, schema and normalizer versions.
2. **Fail-closed resolution**: an adapter invocation must resolve exactly one active source record for the requested provider + sport + competition + category + endpoint/use. Missing, ambiguous, expired, revoked, unknown or out-of-scope records block the call.
3. **Gate before every side effect**: run the decision before cache return, HTTP/health calls, API-credit reservation, budget reservation, normalization that can publish data, or persistence. A cache hit must carry the source ID and contract revision and be revalidated against the current decision.
4. **No cross-sport inference**: `sport` and `competition` are exact scoped identifiers, not free-form values that authorize adjacent leagues. Provider namespaces stay separate.
5. **Audit decision metadata**: record source ID, contract revision, decision, intended use and reason codes with every accepted observation. Do not store secrets or raw credentials.
6. **Separate policy classes**: health probes, operational metadata, odds, results, fixtures, player statistics, injuries and weather may have different intended uses and permissions. Do not infer one permission from another.
7. **No automatic acceptance**: the current catalog must contain no implicitly approved entries. A candidate source stays blocked until human review establishes the relevant rights and technical contract.

## Implementation sequence

- **F3a.10.62**: define a typed, versioned source catalog and exact resolver; test missing, ambiguous, revoked, expired, sport/competition mismatch, endpoint/use mismatch, and contract revision changes.
- **F3a.10.63**: add an injectable eligibility gate to `ProviderRegistry`; apply it before cache reads/returns, provider calls, credit reservations and health probes. Revalidate cache provenance and test that rejected sources cause zero provider calls and zero cache disclosure.
- **F3a.10.64**: add the same gate to direct API-Football fixture/statistics paths and direct weather calls; tests must prove no HTTP/budget reservation/DB write occurs when blocked.
- **F3a.10.65**: trace injury/player-statistics writers and all remaining provider execution entrypoints; close any bypass before considering live source acceptance.
- Only after these controls pass should any provider be considered for a bounded staging smoke test. The gate does not itself prove that a license claim is legally valid.

## Explicit non-actions

No provider/API calls, credentials, credit or request-budget consumption, data imports, migrations, database/Neon writes, backfills, model activation, deployment, Cloudflare changes, production activation, or merges were performed.

## Validation status

Documentation-only audit based on the source files on `staging/p0-security` listed above. No runtime code changed and no test suite was run for this documentation-only commit.
