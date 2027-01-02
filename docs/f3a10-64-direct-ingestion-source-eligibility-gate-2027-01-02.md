# F3a.10.64 — Direct ingestion source eligibility boundary

Date: 2027-01-02
Branch: `provider-direct-ingestion-gate`
Base: `provider-registry-eligibility-gate` (PR #36 head)

## Scope

Closes the direct-client bypass identified in F3a.10.61. Covers the shared asynchronous HTTP client base used by `ApiFootballClient`, `TheOddsApiClient`, and `OpenMeteoClient`, plus default client construction in `pipeline.Data`.

## Changes

- `Base` accepts an injected source gate and denies every request if no gate is configured.
- Exact source authorization runs before cache reads, budget reservations, or HTTP requests in both `get` and `get_typed`.
- The gate receives provider identity, data category, exact endpoint path, request parameters, and intended use (`derived_data`).
- Gate exceptions, denied decisions, and incomplete source provenance raise `ProviderUnavailable` before side effects.
- HTTP cache entries are wrapped with source ID, catalog version, and contract revision. Legacy unscoped entries and entries from a changed/revoked contract are not served.
- `pipeline.Data` passes its optional source gate to the default API-Football, Odds API and Open-Meteo clients. Injected test clients remain explicit test doubles.
- `ProviderSourceCatalog.registry_gate` forwards the endpoint path to a scope resolver when one is supplied, allowing exact matching for direct-client endpoints as well as the registry interface.

## Runtime impact

The default pipeline does not yet inject an approved source gate. Direct API-Football fixture/league requests, direct Odds API client requests, and Open-Meteo geocoding/forecast requests therefore fail closed before cache access, budget reservation, or network calls. Optional weather handling degrades to no weather context; direct Soccer fixture synchronization stops rather than consuming an unapproved feed.

No provider records are approved by this PR. API-Football betting/commercial rights remain unverified, and no assumption is made that free Open-Meteo access authorizes betting-model use.

## Regression coverage

New tests cover missing/denied gate, gate exceptions, no cache read/budget reservation/HTTP request on denial, source provenance on cache writes, cache reuse under an unchanged contract, forced refetch after a contract revision change, and rejection of legacy unscoped cache entries. Catalog tests cover exact endpoint forwarding.

## Explicit non-actions

No provider/API calls, credentials, credits, request budgets, data imports, database/Neon writes, migrations, backfills, model activation, deployment, Cloudflare changes, production activation, or merges were performed.

## Validation status

Implementation and tests authored. CI status pending; no live-provider test executed.
