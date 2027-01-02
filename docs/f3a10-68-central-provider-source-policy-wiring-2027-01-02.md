# F3a.10.68 — Central provider source policy wiring

Date: 2027-01-02
Branch: `central-provider-source-policy`
Base: `news-scraper-source-gate` (PR #41 head)

## Scope

Wire the versioned provider source catalog into WolfEdge's default runtime registry and close an exact-scope substitution gap in the catalog gate adapter.

## Changes

- Added a central pure policy module with one immutable default catalog snapshot.
- The shipped default catalog is deliberately empty; no provider, sport, competition, endpoint, or legal right is auto-approved.
- `build_registry()` now injects a catalog-bound source gate unless the caller explicitly supplies a gate.
- Scope resolution requires the exact adapter provider name, explicit `sport`, explicit `competition`, exact endpoint, category, and intended use.
- The resolver does not infer sport/competition from league aliases, provider names, endpoint strings, or adjacent sports.
- The catalog adapter now verifies that the returned request's provider name and endpoint exactly match the invoking provider and endpoint, in addition to category and intended use.
- Missing scope metadata, unknown catalog entries, and substitutions fail closed.
- An explicitly supplied immutable catalog can be passed to `build_registry(catalog=...)`; this is a construction seam, not a live approval mechanism.

## Runtime impact

The default runtime now uses a central policy object rather than an absent gate. Since its catalog is empty, external provider data remains unavailable by default. This is intentional until a source's commercial, betting, upstream, sport/competition, endpoint, and intended-use rights have been reviewed and explicitly represented in a versioned catalog.

Existing direct clients still receive the registry's same source gate through the protected pipeline call sites. Missing explicit sport/competition metadata is rejected; no fallback or scope inference is introduced.

## Regression coverage

- Default catalog is empty and denies a plausible source.
- Default registry has a central gate.
- Exact scope resolver requires explicit sport, competition, and endpoint.
- An explicitly approved test catalog resolves only its exact provider/sport/competition/category/endpoint/use.
- Provider and endpoint substitutions are rejected by the catalog adapter.
- Existing catalog lifecycle, rights, temporal activation, cache provenance, direct-client and scraper tests remain in place.

All tests are offline and use synthetic test contracts. No live provider calls are part of validation.

## Explicit non-actions

No provider/API calls, credentials, credits, request-budget reservations, source approvals, data imports, database/Neon writes, migrations, backfills, model activation, deployment, Cloudflare changes, production activation, or merges.

## Validation status

Implementation, tests, and documentation authored. CI pending.
