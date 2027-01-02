# F3a.10.50 — Provider identity claim event schema design

Date: 2027-01-02
Branch: nba-canonical-game-identity
Status: design-only; not a migration approval.

## Purpose

Translate the pure append-only event contract into a database design that preserves provider namespace, typed canonical references, provenance, bitemporal history, and visible conflicts. This document does not change models, migrations, readers, writers, or production data.

## Proposed table

Proposed table: provider_identity_claim_events.

| Column | Type / rule | Purpose |
|---|---|---|
| event_id | UUID primary key, immutable | Globally unique event identity |
| sport | non-empty bounded text | Sport namespace |
| entity_type | check: team, player, game | Provider-side entity kind |
| provider | non-empty bounded text | Provider namespace |
| external_id | opaque non-empty text | Never cast provider IDs to integers |
| status | verified/unresolved/conflict/revoked | Claim state |
| valid_from, valid_to | timestamptz, half-open interval | Domain-valid time |
| recorded_at | timestamptz, immutable | System-known time |
| canonical_team_id | nullable FK to teams | Typed team target |
| canonical_player_id | nullable FK to players | Typed player target |
| canonical_match_id | nullable FK to matches | Typed game target |
| evidence_ref | non-empty immutable reference/hash | Evidence provenance |
| source | non-empty text | Source / ingestion channel |
| reviewer | nullable text | Human review attribution |
| supersedes_event_id | nullable self-FK, delete restricted | Append-only correction chain |

The external entity game maps only to canonical matches.id. The current pure NBA resolver's entity_type=match lookup is a compatibility naming detail; the database contract should use game for provider-side identity and canonical_match_id for its target. Before a persistence adapter is introduced, align the pure resolver vocabulary explicitly rather than silently aliasing types.

## Database constraints

1. Primary key on event_id; never update or delete an event.
2. Check valid_to IS NULL OR valid_to > valid_from.
3. Exactly one typed target is present only for a verified claim, and its target type matches entity_type: team -> canonical_team_id; player -> canonical_player_id; game -> canonical_match_id. For unresolved/conflict/revoked events, all canonical target columns are NULL.
4. Composite unique key (event_id, sport, entity_type, provider, external_id) plus composite self-FK from (supersedes_event_id, sport, entity_type, provider, external_id) to that key. This makes a supersession parent belong to the exact same provider key. The self-FK uses RESTRICT semantics.
5. Do not add a uniqueness constraint for one active claim per provider key or canonical target. Multiple independent overlapping claims must remain visible to the pure resolver and resolve as conflict.
6. Do not make supersedes_event_id unique. Branching successors are retained as evidence and fail closed in the resolver; silently discarding a competing successor would erase conflict evidence.
7. FK target deletion should be restricted while referenced by claims. Canonical entity deletion/retirement policy needs explicit review before migration.

Cross-row rules that ordinary CHECK constraints cannot safely enforce (strictly increasing recorded_at, acyclic/linear supersession chain, immutable update/delete) require a transaction-safe adapter and possibly database triggers or permissions. Do not rely on application-only checks for concurrency-sensitive invariants. A branching chain remains representable and visible; the resolver returns conflict.

## Bitemporal semantics

- valid_from <= identity_valid_at < valid_to when valid_to is present.
- recorded_at < known_at (strict).
- A successor is a complete replacement event and does not mutate its parent.
- A query with known_at before the successor's recorded_at must still resolve against the parent.
- A successor with status unresolved/conflict/revoked must never fall back to the older verified parent.
- Independent claims with non-overlapping validity intervals are allowed; overlapping independent claims are conflicts.

## Read adapter contract

The adapter must fetch the complete event history for the exact provider key (sport, entity_type, provider, external_id) visible at known_at, including all relevant supersession parents and branches. It must not use ORDER BY recorded_at DESC LIMIT 1, DISTINCT ON, or another SQL winner-selection shortcut. Pass every visible event to the pure resolver.

For NBA, resolve provider game ID and both provider team IDs independently. Then require the canonical match's exact participant pair to equal the two resolved canonical teams, allowing only the same pair in reversed orientation. Canonical IDs belong in a derived projection first; immutable provider observations remain unchanged. Unresolved/conflicting results remain auditable but cannot enter canonical joins.

## Indexes

Start with only the primary key and the composite self-FK support key. Add an exact-key lookup index on (sport, entity_type, provider, external_id, recorded_at) only after validating query plans on representative SQLite/PostgreSQL datasets. Do not add an active-claim uniqueness index. Avoid speculative indexes on the NBA observation table.

## Required migration and concurrency tests

- Fresh SQLite and PostgreSQL migration upgrade/downgrade behavior.
- Typed-target XOR and entity-type matching checks.
- Duplicate event ID rejected globally.
- Supersession FK rejects a parent from another provider key.
- Two independent conflicting verified claims both persist and resolver returns conflict.
- Two successor branches both persist and resolver returns conflict.
- Concurrent insertions cannot silently erase either competing claim.
- Update/delete of existing events is rejected by DB policy.
- Strict recorded_at < known_at and half-open valid_to boundaries.
- Canonical target FK integrity for teams, players, and matches.
- NBA game mapping plus both team mappings must match canonical Match participants.

## Explicit non-actions

No migration, ORM model, trigger, database connection, data read/write, backfill, provider request, credit spend, deployment, Cloudflare change, or model/stake activation. This design must receive a separate code review before implementation.