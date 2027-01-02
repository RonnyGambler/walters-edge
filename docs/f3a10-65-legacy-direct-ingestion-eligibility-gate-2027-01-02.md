# F3a.10.65 — Legacy direct-ingestion eligibility boundary

Date: 2027-01-02
Branch: `legacy-provider-ingestion-gate`
Base: `provider-direct-ingestion-gate` (PR #37 head)

## Audit outcome

The shared API-Football client and API-Sports client already contain fail-closed eligibility checks. The remaining legacy gaps were:
- `ApiFootballInjuries.fetch_reports()` and `fetch()` created a fresh `ApiFootball()` without forwarding the injected gate.
- `NewsApi.headlines()` made direct HTTP requests without source eligibility.
- `OpenMeteo.geocode()`, `forecast()`, and `utc_offset_hours()` made direct HTTP requests without source eligibility.
- NewsAPI and Open-Meteo provider adapters did not forward the registry gate to their nested clients.
- NewsAPI and Open-Meteo health methods performed external requests without a reliable adapter-level source contract. Those probes are disabled; registry health probes remain separately controlled by `health_gate`.

## Changes

- Injury ingestion now accepts a source gate and forwards it to every API-Football client instance, including the additive report path and legacy flat-list path.
- NewsAPI requires exact `news` / `/everything` eligibility before HTTP.
- Open-Meteo requires exact `weather` / `/search` or `/forecast` eligibility before geocoding, forecasts, or UTC-offset requests.
- Provider adapters propagate the registry's gate into nested clients.
- Unscoped direct clients fail closed; no compatibility fallback or implicit approval is added.
- NewsAPI and Open-Meteo health probes are disabled until separately designed and explicitly authorized.

## Remaining direct legacy callers

Direct construction of `ApiFootball()`, `ApiSports()`, `NewsApi()`, or `OpenMeteo()` without an injected gate now fails closed before their provider HTTP call (API-Football and API-Sports already had this behavior; NewsAPI/Open-Meteo now match it). Local file-backed injury data is not an external provider and remains available as a local source. Existing pipeline calls that do not yet inject an approved catalog consequently degrade safely rather than making unapproved external requests.

## Regression coverage

Added offline tests for missing-gate denial before HTTP, authorized exact endpoints, direct Open-Meteo geocode/forecast, and the legacy API-Football injury report path. Tests use fake HTTP and never call providers.

## Explicit non-actions

No provider/API calls, credentials, credits, request-budget reservations, data imports, database/Neon writes, migrations, backfills, model activation, deployment, Cloudflare changes, production activation, or merges were performed.

## Validation status

Code, regression tests, and documentation authored. CI pending. No live provider test executed.
