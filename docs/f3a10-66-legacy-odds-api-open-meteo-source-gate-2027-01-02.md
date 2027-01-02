# F3a.10.66 — Legacy Odds API and Open-Meteo source gate

Date: 2027-01-02
Branch: `legacy-odds-weather-source-gate`
Base: `legacy-provider-ingestion-gate` (PR #38 head)

## Scope

Closes the remaining legacy direct HTTP and credit-reservation paths for The Odds API and Open-Meteo identified in the provider-ingestion boundary audit.

## Changes

- Legacy `OddsApi.upcoming` and `OddsApi.scores` require exact source authorization before reserving shared API credits or issuing HTTP.
- Authorization scope includes competition, endpoint, markets/regions or score window, and intended use. API secrets are excluded from the policy parameters.
- The registry-backed `TheOddsApi` adapter authorizes the active-sports catalog before reading its cache, then authorizes the exact odds endpoint before checking active sports or reserving credits.
- The Odds API provider exposes an exact endpoint resolver for registry-level authorization.
- Legacy `OpenMeteo.geocode`, `forecast`, and `utc_offset_hours` authorize their exact endpoint before HTTP.
- Registry-backed Open-Meteo forecast adapter exposes `/forecast` and passes the same source gate into the nested client.
- Direct legacy pipeline calls to Odds API scores and Open-Meteo geocoding/timezone now receive the registry source gate.
- No source is pre-approved. Missing, denied, exceptional, or incomplete policy decisions stop before external side effects.

## Runtime behavior

The default registry still has no approved catalog injected. These direct paths therefore fail closed by default. Weather may be absent and score/odds ingestion may be withheld until a reviewed exact source scope is approved. This is intentional; no free-tier or provider terms are treated as automatic commercial/betting permission.

## Regression tests

Added tests for denial before Odds API credit reservation/HTTP, secret-free scope parameters, exact Odds API endpoint, denial before Open-Meteo HTTP, geocoding endpoint scope, active-sports cache gating, and registry endpoint resolution.

## Explicit non-actions

No provider calls, credentials, credits, request-budget reservations, data imports, database/Neon writes, migrations, backfills, model activation, deployment, Cloudflare changes, production activation, or merges.

## Validation status

Implementation, tests, and documentation authored. CI pending; no live-provider execution.
