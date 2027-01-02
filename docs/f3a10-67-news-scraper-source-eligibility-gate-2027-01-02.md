# F3a.10.67 — News scraper source eligibility gate

Date: 2027-01-02
Branch: `news-scraper-source-gate`
Base: `legacy-odds-weather-source-gate-rebased` (PR #40 head)

## Scope

Closes the remaining direct browser/scraper path identified in the ingestion-boundary audit. The NewsAPI adapter is already protected by ProviderRegistry; this block covers user-configured `SCRAPE_TARGETS`, which bypassed that registry.

## Changes

- `scrape_headlines` accepts the shared source gate and requires an explicit eligible decision for every exact target URL.
- The gate receives provider identity `scrape_targets`, category `news`, exact URL endpoint, team, and host.
- Authorization occurs before robots.txt retrieval, Playwright import/browser startup, throttling, or page navigation.
- Missing, denied, exceptional, or incomplete gate decisions skip the target without external requests.
- Invalid non-HTTP(S) targets are rejected before source authorization.
- `refresh_news` passes the registry's source gate into the scraper. NewsAPI remains independently gated by ProviderRegistry.
- No target URLs are approved by this PR; exact host/URL scope and applicable terms must be reviewed.

## Runtime behavior

The default registry has no approved catalog injected. Therefore user-configured scraping produces no data until an exact target scope is reviewed and authorized. This is intentional; robots.txt permission alone is not treated as commercial/betting data permission.

## Regression tests

Added tests for missing gate, denied target, exact URL/host scope, authorization-before-robots ordering, and rejection of non-HTTP(S) targets. All tests are offline and use injected fakes.

## Explicit non-actions

No websites visited, robots.txt fetched, browser started, provider/API calls, credentials, credits, data imports, database/Neon writes, migrations, backfills, model activation, deployment, Cloudflare changes, production activation, or merges.

## Validation status

Implementation, tests, and documentation authored. CI pending.
