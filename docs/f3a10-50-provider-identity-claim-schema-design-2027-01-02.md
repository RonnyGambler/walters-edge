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
| entity_type | check: team, game (player deferred) | Provider-side entity kind |
| provider | non-empty bounded text | Provider namespace |
| external_id | opaque non-empty text | Never cast provider IDs to integers |
| status | verified/unresolved/conflict/revoked | Claim state |
| valid_from, valid_to | timestamptz, half-open interval | Domain-valid time |
| recorded_at | timestamptz, immutable | System-known time |
| canonical_team_id | nullable FK to teams | Typed team target |

| canonical_match_id | nullable FK to matches | Typed game target |
| evidence_ref | non-empty immutable reference/hash | Evidence provenance |
| source | non-empty text | Source / ingestion channel |
| reviewer | nullable text | Human review attribution |
| supersedes_event_id | nullable self-FK, delete restricted | Append-only correction chain |

The external entity type `game` maps only to canonical `matches.id`. The pure NBA resolver and event resolver use the same provider-side vocabulary (`team`, `player`, `game`); `canonical_match_id` is the typed target for a verified game claim. No implicit alias from `match` is accepted at the provider-identity boundary. The pure event resolver rejects entity types outside this allowlist.

## Canonical base-table migration dependency

The initial migration run exposed that `teams` and `matches` were historically created by `Base.metadata.create_all()` rather than by the Alembic chain. A clean database running `alembic upgrade head` therefore had no target tables for typed foreign keys. Revision `0022_core_team_match_tables` now reconciles this: it creates the canonical tables only when absent, preserving application-created tables, and revision `0023_provider_identity_claim_events` then adds the typed foreign keys. Its downgrade intentionally preserves the core tables and their data.

## Canonical player dependency

The current repository does not define a canonical `players` table or a persisted player target. Therefore player claims are excluded from this migration. Do not create a dangling FK or treat provider player IDs as canonical IDs. Keep pure player claim resolution available, but defer persisted `player` claims until a canonical player registry and its lifecycle/identity contract are designed and migrated. The first persistence migration should explicitly limit persisted entity types to `team` and `game`, unless the canonical player table is introduced in a separately reviewed prerequisite migration.

## Database constraints

1. Primary key on event_id; never update or delete an event.
2. Check valid_to IS NULL OR valid_to > valid_from.
3. Exactly one typed target is present only for a verified claim, and its target type matches entity_type: team -> canonical_team_id; game -> canonical_match_id. Persisted player claims are deferred until a canonical players table exists. For unresolved/conflict/revoked events, all canonical target columns are NULL.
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
- Canonical target FK integrity for teams and matches. Player FK tests are required only after the canonical player registry exists.
- NBA game mapping plus both team mappings must match canonical Match participants.

## Explicit non-actions

Migrations 0022/0023, the ORM model, and SQLite constraint tests are implemented on the PR branch; the clean-database PostgreSQL failure is being addressed by adding the missing core-table migration prerequisite. No provider read/write, backfill, credit spend, deployment, Cloudflare change, or model/stake activation has occurred. The migration remains subject to exact-SHA CI and review.

## Read-only persistence adapter

The read adapter in `backend/app/engine/provider_identity_claim_store.py` loads the complete exact-key history for one persisted entity and only rows with `recorded_at < known_at`. It does not apply a latest-row filter or choose a canonical winner in SQL. It converts typed team/game targets into the persistence-agnostic event shape and delegates all conflict, supersession, and validity-time decisions to `resolve_identity_claim_events`.

SQLite does not preserve timezone metadata for `DateTime(timezone=True)`; the adapter treats naive values returned by SQLite as UTC because persistence writes are required to normalize timestamps to UTC. PostgreSQL aware timestamps are normalized to UTC. Player claims are rejected by this adapter until a canonical player registry exists.

Adapter tests cover competing claims remaining visible, strict known-at cutoff, and rejection of player persistence.


## Persisted NBA game projection

The adapter now also exposes `resolve_persisted_nba_game_identity`. It independently resolves the provider game ID and both provider team IDs using the bitemporal claim-event resolver, then reads the claimed canonical Match and delegates exact participant-pair validation to the pure NBA game resolver. Reversed participant orientation is accepted only when the unordered canonical pair is identical. Missing, unresolved, revoked, or conflicting claims fail closed. This remains a read-only projection: it does not modify provider observations, canonical teams, matches, or claim events.

SQLite integration tests cover a valid projection, reversed participant orientation, and a mismatched canonical participant pair.
