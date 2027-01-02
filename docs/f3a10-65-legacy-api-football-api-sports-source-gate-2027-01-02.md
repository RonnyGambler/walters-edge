# F3a.10.65 — Legacy API-Football and API-Sports source gate

Date: 2027-01-02
Branch: `legacy-provider-ingestion-gate`
Base: `provider-direct-ingestion-gate` (PR #37 head)

## Scope

Closes legacy direct-request bypasses found during the F3a.10.61/F3a.10.64 ingestion-boundary audit across API-Football, API-Sports, NewsAPI, and Open-Meteo. Odds API remains a separate follow-up block.

## Changes

- Adds a shared `require_source_eligibility` helper. Missing gates, gate exceptions, denied decisions, and missing source/catalog/contract audit metadata fail closed.
- Legacy `ApiFootball._get` and paginated `_get_page` authorize exact endpoint/category/params before cache reads, shared daily budget reservations, or HTTP requests.
- API-Football source category is `stats` for fixtures/statistics/H2H and `injuries` for injury reports.
- The registry passes exact endpoint paths to its source gate when a provider exposes `endpoint_for`.
- API-Football stats and injury provider adapters expose their endpoint scopes and receive the registry's source gate. Nested API-Football calls therefore re-check the same exact endpoint contract.
- Direct API-Football callers in the legacy pipeline, H2H view, and competition resolver receive the registry gate. With no configured catalog they stop before external side effects.
- API-Sports historical game requests require an explicit `results` source authorization before creating/using the HTTP client.
- API-Football injury report and flat-list ingestion forward the exact gate into every nested API-Football client.
- NewsAPI requires exact `news` / `/everything` eligibility before HTTP; its provider adapter forwards the registry gate.
- Open-Meteo requires exact `weather` / `/search` or `/forecast` eligibility before geocoding, forecasts, and timezone requests; its adapter forwards the registry gate.
- NewsAPI and Open-Meteo external health probes are disabled pending explicit probe contracts; registry health probes remain controlled by the independent health gate.

## Runtime behavior

The default registry still has no approved catalog injected. Therefore direct API-Football, API-Sports, NewsAPI, and Open-Meteo requests fail closed by default. No source is approved by this PR. Existing registry-managed API-Football paths require both the registry-level scope and the nested exact endpoint authorization.

## Regression tests

Added tests for missing-gate denial before cache/budget/HTTP, exact endpoint forwarding, paginated request denial, API-Sports sport/endpoint scope, NewsAPI and Open-Meteo direct calls, and API-Football injury reports.

## Explicit non-actions

No provider calls, credentials, credits, request-budget reservations, data imports, database/Neon writes, migrations, backfills, model activation, deployment, Cloudflare changes, production activation, or merges.

## Validation status

Code, tests, and documentation authored. CI pending. No live-provider execution.
