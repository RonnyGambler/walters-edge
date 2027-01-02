# F3a.10.46 — NBA canonical identity persistence boundary

Date: 2027-01-01
Base: `staging/p0-security` at `b937f099c3391d98b3b6a7e741f935b473529032`

## Scope

Read-only audit of the current NBA observation schema/migration, persistence writer, as-of reader, and existing pure identity resolvers. This document specifies the next safe persistence boundary; it does not add a schema or runtime adapter.

## Existing NBA observation storage

Migration `0014_nba_team_game_observations.py` and model `NBATeamGameObservation` persist:

- `provider`, `provider_game_id`, `provider_team_id`, `opponent_provider_team_id`;
- game and observation timestamps;
- status, box-score values, and normalizer version.

The unique key is `(provider, provider_game_id, provider_team_id, observed_at)`. This correctly namespaces opaque provider identifiers and allows append-only corrections at later observation timestamps. The writer validates a reciprocal two-team pair and leaves transaction ownership with the caller.

The table has no foreign key to `teams` or `matches`, and no canonical game/team identity columns. Its indexes are individual indexes, not a composite lookup index for the provider-scoped game/team/as-of access pattern. The current reader requires an explicit provider, selects the latest observation before a cutoff for each provider game/team, and retains only reciprocal pairs. It is provider-scoped, not canonicalized.

## Existing identity resolution contracts

- `resolve_identity()` supports exact `(sport, entity_type, provider, external_id)` records with validity intervals and verified/unresolved/conflict/revoked statuses.
- `resolve_team_identity()` and `resolve_player_identity()` support provider-scoped bitemporal rows, with `valid_from/valid_to` and `recorded_at`; append-only correction/revocation events can supersede earlier events.
- These are pure functions. No persistence adapter or NBA production callsite currently supplies stored crosswalk records to them.
- The generic resolver's `entity_type="fixture"` shape is a pure contract, not proof that NBA game identity is persisted.

## Required persistence contract before runtime integration

### 1. Keep claims separate from observations

Add a dedicated append-only provider identity claim store rather than adding nullable canonical IDs directly to the observation table as an initial shortcut. A claim must retain:

- exact sport, entity type (`team`, `player`, or `game`), provider, and opaque external ID;
- typed canonical target (`team_id`, `player_id`, or `match_id`) with database-level target integrity;
- status (`verified`, `unresolved`, `conflict`, `revoked`);
- identity-valid interval, recorded-at timestamp, evidence reference/hash, reviewer/source provenance;
- immutable event ID and optional superseded event ID.

Do not allow a row to point at more than one canonical target type. Do not encode a provider ID as an integer merely because one provider currently emits numeric strings.

### 2. Preserve conflict visibility

Do not create a uniqueness rule that silently chooses one active mapping for an exact provider key. The read adapter must return every applicable claim to the pure resolver so overlapping verified targets, unresolved competitors, explicit conflicts, and revocations remain observable and fail closed.

A database constraint may reject malformed rows and duplicate event IDs, but must not erase legitimate conflicting evidence before the resolver sees it. The exact representation of conflict evidence and supersession chains must be settled before migration.

### 3. Pure event-resolution contract added on the NBA identity branch

`backend/app/engine/identity_claim_events.py` now defines a persistence-agnostic event contract with immutable `event_id`, exact provider namespace, one optional positive canonical target for verified claims, half-open identity-valid intervals, strict system visibility (`recorded_at < known_at`), evidence/source provenance, optional reviewer, and an explicit `supersedes_event_id` link. A successor is a complete replacement claim; it never edits its predecessor. A correction is invisible before its own `recorded_at`, so earlier `known_at` queries continue to see the predecessor. Missing parents, cross-key links, non-increasing recorded times, branching successors, duplicate event IDs for the exact key, and overlapping independent claims fail closed. Non-overlapping independent validity intervals are allowed.

This is a pure contract only. The event ID still needs a database-wide unique constraint, and target-type integrity, FK behavior, concurrent writes, and a complete database adapter remain open work. No schema or persistence code is implied by this module.

### 4. Resolve games separately from teams

A provider game ID requires an explicit mapping to canonical `Match.id`; matching by date, score, venue, or team names is not sufficient. A game claim must also be checked against the two independently resolved canonical teams and the match's home/away participants (allowing orientation reversal only when explicitly represented by the provider event). A mismatch is a conflict, not an invitation to search for another match.

### 5. Use two time axes

For historical/as-of consumers, resolve with both:
- `identity_valid_at`: when the mapping is true in the sports domain;
- `known_at`: what WolfEdge had recorded before the prediction/evaluation cutoff.

Use half-open validity intervals `[valid_from, valid_to)` and strict `recorded_at < known_at`, matching existing resolver semantics. Never use today's roster or current crosswalk to rewrite what was knowable at a historical cutoff.

### 6. Adapter and read-path behavior

The future adapter should:
1. Load all claims for exact provider/sport/entity/external ID, including relevant supersession/revocation events.
2. Pass the complete set to the pure resolver without selecting a winner in SQL.
3. Resolve both team IDs and the game ID independently.
4. Verify that the two resolved canonical teams are exactly the participants in the resolved canonical match.
5. Attach canonical IDs only in a derived read projection initially; do not mutate immutable provider observations.
6. Exclude unresolved/conflicting observations from canonical model joins while preserving them for audit.
7. Keep provider-scoped efficiency and walk-forward paths unchanged until the canonical projection is independently validated.

## Indexing and operational considerations

The existing NBA observation uniqueness constraint is appropriate for idempotent append-only writes. Before adding indexes, capture actual query plans and expected query volume. A likely candidate is a composite index beginning with `provider, provider_game_id, provider_team_id, observed_at`, but it may duplicate the unique index depending on the database and access pattern; do not add it without measurement.

Crosswalk indexes should support exact namespaced-key retrieval and bitemporal filtering. Index design must not imply uniqueness of the active claim. Evidence payloads should be stored by immutable reference/hash rather than copied into every observation.

## Required tests before any schema/runtime PR

- Same external numeric/string ID under different providers never collides.
- Same provider game ID with a different pair of provider teams is rejected as a contradictory game identity.
- Two verified claims to different canonical teams or matches return conflict.
- A verified claim plus unresolved/conflict evidence does not resolve.
- Revocation and supersession are append-only and respect `known_at`.
- `valid_to` is exclusive and `recorded_at == known_at` is not visible.
- Canonical match participants must equal the resolved provider team pair, in a permitted orientation.
- A player identity and historical player-team affiliation are resolved independently.
- An unresolved/conflicting row remains stored but never enters canonical ratings/efficiency joins.
- SQLite and PostgreSQL migration/constraint behavior is tested, including concurrent claim insertion.

## Decision

No migration, model, runtime, or reader change is justified in this audit. The existing provider-scoped NBA data is safely isolated; the missing piece is an auditable provider-game/team claim store and a read-only canonical projection. Implementing only team crosswalks without the game crosswalk would still leave the Match join unsafe.

## Explicit non-actions

No provider calls or credits, no database reads, no backfills, no schema changes, no deployment, no Cloudflare changes, and no model/calibrator/stake activation.
