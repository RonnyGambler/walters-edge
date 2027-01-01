# F3a.10.34 — namespaced identity crosswalk read contract

**Date:** 2027-01-01  
**Branch:** `identity-crosswalk-read-contract` (PR targets `staging/p0-security`)

## Scope

This block defines and tests a pure, read-only resolution contract. It does not add a table, migration, collector integration, or live mapping. Persistence is intentionally deferred until provider ownership, review, licensing, and retention decisions are approved.

## Identity key

A lookup is exact across all four dimensions:

- `sport` — `SOC` or `NBA` (not inferred from the provider ID).
- `entity_type` — currently `fixture` or `team` as a contract value.
- `provider` — stable provider namespace, e.g. `api_football` or `the_odds_api`.
- `external_id` — opaque text; preserve leading zeros and never coerce to integer.

The target is the existing internal integer ID (`matches.id` for fixtures, `teams.id` for teams). Existing `Match.fixture_id` remains legacy API-Football data and is not redefined as a global key.

## Temporal and status semantics

- `valid_from` is inclusive; `valid_to` is exclusive; all timestamps must be timezone-aware.
- `verified`: one active, reviewed mapping may resolve to an internal ID.
- `unresolved`: an explicit candidate exists but cannot be used.
- `conflict`: explicit conflict or competing active candidates; never return an internal ID.
- `revoked`: an active revocation acts as a tombstone for the exact provider key and suppresses any overlapping older verified mapping; resolution returns `unknown`.
- `unknown`: no active record exists for the exact namespaced key.

A verified row plus any active unresolved competitor is a conflict. Multiple verified targets are a conflict. Duplicate verified rows for the same target collapse to one target in this pure contract; a future persistence layer should still enforce uniqueness and audit duplicate records.

## Safety boundaries

- Never match by team name, date, arena, league label, or numeric coincidence.
- Never cross provider namespaces implicitly.
- Soccer API-Football fixture IDs remain scoped to API-Football.
- NBA game/team IDs remain opaque provider-scoped strings.
- No automatic verification, source precedence, venue inference, or lifecycle policy is introduced here.
- This reader contract must not be connected to collectors, odds joins, evaluators, or stakes until the persistence/review policy and data licensing/retention are approved.

## Approval still required before persistence

Provider namespace registry; who may verify/revoke; evidence required per entity type; review history and reason codes; source precedence; licensing and retention; correction/revocation workflow; conflict resolution ownership. These are product/data-governance decisions, not safe defaults to invent in code.

## Verification

Unit tests cover exact namespace isolation, unknown/unresolved/conflict states, revocation, temporal boundaries, and invalid records. PR #17 is open; no CI run has yet been returned for its current head, so execution and CI approval remain pending.
