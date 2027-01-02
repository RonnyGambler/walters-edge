# F3a.10.62 — Versioned provider source catalog

Date: 2027-01-02
Branch: `provider-source-catalog`
Base: `provider-source-eligibility-validator` (PR #33 head)

## Scope

Adds a pure, immutable, in-memory catalog snapshot and exact resolver on top of the fail-closed source contract introduced in PR #33. It does not connect providers, persistence, Neon, or runtime ingestion callsites.

## Contract

Each record binds one source contract to exact provider, sport, competition, category and endpoint scope, with a catalog contract revision, approval status and timezone-aware active interval. Only a uniquely matching, explicitly approved, currently active source can resolve as eligible.

The resolver blocks missing, duplicate/ambiguous, candidate, revoked, not-yet-active, expired, rights-ineligible, and unsupported-use cases. Scope comparison is exact: no case folding, alias inference, competition inheritance, or cross-sport fallback. Point-in-time evaluation inherits the requirement for explicit availability-time semantics from the source eligibility contract.

Catalog snapshots are frozen dataclasses with a version. Duplicate source+category+endpoint records and mutable list snapshots are rejected; a single provider source may expose multiple separately scoped endpoints. The resolver returns source ID, catalog version and contract revision for downstream audit binding.

## Deliberate boundaries

- This is not legal review and does not independently prove a license claim.
- An `approved` record must be created only after human review; the code does not auto-approve candidates.
- No persistent history is written. A future persistent registry must be append-only/versioned and retain superseded/revoked history.
- This block does not wire the catalog into `ProviderRegistry`, direct API-Football, weather, health probes, cache, credit reservations or database writes. Those are later blocks.
- No source entries are supplied or pre-approved.

## Tests

Tests cover exact positive resolution, provider/sport/competition/category/endpoint mismatches, missing source, candidate and revoked states, active-window boundaries, ambiguous duplicate scope, use-specific rights, point-in-time timestamp and historical-retention requirements, endpoint scoping, immutable snapshot shape, approval timestamp, timezone awareness and revision audit output.

## Explicit non-actions

No provider/API calls, credentials, credit/request-budget consumption, data imports, migrations, Neon/database writes, backfills, model activation, deployment, Cloudflare changes, production activation or merges were performed.
