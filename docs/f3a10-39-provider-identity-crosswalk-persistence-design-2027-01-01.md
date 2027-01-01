# F3a.10.39 — provider identity crosswalk persistence design

**Date:** 2027-01-01  
**Status:** design only; no schema or runtime changes.

## Inputs reviewed

- `backend/app/engine/identity_crosswalk.py` (pure resolver contract).
- `backend/app/models.py` (canonical and provider observation models).
- `backend/app/engine/historical_backfill.py` (API-Football fixture identity and reconciliation).
- `backend/app/pipeline.py` (legacy match lookup and cross-provider fallback).
- `docs/f3a10-35-existing-identity-storage-inventory-2027-01-01.md`.
- `docs/f3a10-36-read-only-identity-collision-audit-plan-2027-01-01.md`.

## Confirmed storage boundaries

1. `matches` is unique on `(league, ext_id)`; `fixture_id` is nullable and not unique. The legacy `find_match` helper now verifies sport and canonical home/away IDs for exact hits, and only accepts a unique same-sport cross-provider fallback.
2. `teams.api_id` is nullable and unique on `(sport, api_id)`; its model comment and current use identify it as API-Football's team ID. It is not a general provider namespace.
3. NBA team-game observations preserve `provider`, `provider_game_id`, `provider_team_id`, and opponent provider ID as opaque strings. They do not currently point to canonical match/team rows.
4. Odds snapshots preserve `provider` and `provider_event_id`; snapshots and observations intentionally remain append-only and currently have no canonical match foreign key.
5. Injury observations preserve provider-scoped player/team/fixture identifiers but likewise do not establish canonical identity.
6. The resolver's contract is exact-key only, time-aware, and fail-closed. Active revocations suppress older overlapping verified claims; unresolved/conflicting claims prevent automatic resolution.

## Recommended persistence shape

Do not repurpose `matches.ext_id`, `matches.fixture_id`, or `teams.api_id` as a universal crosswalk. Keep source observations immutable and add a separate identity-claim ledger.

### Candidate table: `provider_identity_claims`

Proposed fields:
- `id` primary key.
- `sport`, `entity_type`, `provider`, `external_id`: required, normalized only for controlled provider/sport/entity codes; external ID remains opaque and case-preserving.
- `status`: `verified`, `unresolved`, `conflict`, or `revoked`.
- `valid_from`, `valid_to`: timezone-aware, half-open interval [from, to).
- `team_id`, `match_id`: nullable canonical references for currently modeled entity types.
- `evidence_ref`, `evidence_hash`, `normalizer_version`: provenance and reproducibility.
- `reviewed_by`, `reviewed_at`, `review_ticket`: explicit human/controlled approval provenance.
- `recorded_at`, `supersedes_id`: append-only history and correction lineage.

Checks:
- non-empty sport/entity/provider/external key.
- valid status and `valid_to IS NULL OR valid_to > valid_from`.
- a verified team claim has only `team_id`; a verified match claim has only `match_id`; non-verified rows have neither.
- foreign keys use RESTRICT; no cascade deletion of identity evidence.
- initial supported entity types should be limited to `team` and `match`. Do not create a player mapping until a canonical player entity exists.

The resolver can expose one generic `internal_id` after the typed FK has been selected by entity type. This preserves referential integrity without pretending a polymorphic integer FK is safe.

## Critical uniqueness and conflict decision

Do **not** add a simple unique constraint on the active provider key or a PostgreSQL exclusion constraint in the first migration. The current resolver intentionally needs to observe overlapping active claims so it can return `conflict` rather than silently hide evidence. A uniqueness rule that prevents competing claims would make the conflict state impossible to represent; a rule that arbitrarily chooses one claim would be unsafe.

Before implementation, decide whether:
- conflicts are represented by a `conflict` claim plus linked candidate rows, or
- multiple verified claims are retained and the resolver derives conflict from their distinct canonical IDs.

The second option matches the current pure resolver more directly, but needs a controlled writer path that serializes changes per exact provider key (for PostgreSQL, transaction-scoped advisory lock or equivalent) and requires review provenance. Idempotency should use a deterministic evidence/claim fingerprint, not an over-broad unique constraint on the provider key.

Indexes to evaluate:
- exact lookup: `(sport, entity_type, provider, external_id, valid_from, valid_to)`.
- reverse lookup: `(entity_type, team_id)` and `(entity_type, match_id)` using partial indexes.
- review queue: `(status, recorded_at)` for non-verified claims.
No index or constraint should collapse distinct historical intervals or evidence rows.

## Resolver adapter contract

A read adapter should:
1. Require explicit `as_of` and exact sport/entity/provider/external ID.
2. Load every claim whose half-open validity interval contains `as_of`.
3. Pass all rows to `resolve_identity()` without pre-selecting one winner.
4. Preserve tombstone/revocation semantics.
5. Return `unknown`, `unresolved`, `conflict`, or `verified`; callers must handle all states explicitly.
6. Never fall back to fuzzy team names, dates, numeric ID coincidence, or a different provider.
7. Avoid caching a verified mapping beyond its validity boundary. Cache keys must include the complete namespaced identity and the temporal/version context.

Writers must be separate from reads, append-only, audited, and unavailable to normal ingestion jobs. Ingestion can submit unresolved evidence for review but cannot self-verify a crosswalk.

## Rollout sequence

1. Obtain and review outputs from the F3a.10.36 read-only collision queries against an explicitly approved read-only replica. The queries have not been run.
2. Decide the conflict representation and supported entity types.
3. Add model + migration with PostgreSQL constraints and SQLite test equivalents; test upgrade/downgrade and concurrent writer behavior.
4. Add repository adapter tests proving all overlapping rows reach the pure resolver.
5. Add an explicit review/write service with immutable audit provenance; no ingestion caller yet.
6. Add read-only observability for unresolved/conflict counts by sport/provider.
7. Only then consider connecting selected read callsites. No automatic adoption/backfill.

## Explicitly out of scope

- No production or replica database reads were performed.
- No schema, migration, model, provider integration, or runtime changes were made.
- No historical records were rewritten and no backfill was run.
- No provider API calls or credits were consumed.
- No crosswalk is active in ingestion, odds matching, NBA observations, injury observations, or settlement.
- No deployment or Cloudflare work.

## Exit criteria for implementation

Do not implement persistence until the collision audit is reviewed and the conflict representation is decided. The first migration must be additive, preserve append-only evidence, retain exact provider namespace, enforce typed canonical foreign keys, and prove PostgreSQL concurrency semantics in CI.
