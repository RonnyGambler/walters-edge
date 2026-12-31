# Provider event → canonical Match crosswalk design (Gate F)

Date: 2026-12-31
Status: design only; no schema, migration, runtime wiring, provider call, or backfill.

## Purpose

Connect an immutable bookmaker odds snapshot's `provider_event_id` to the application's canonical `Match.id` without guessing fixture identity. The odds ledger deliberately stores provider-native event IDs; the current Top5 and prediction domain use `Match.id`. A future Prediction → odds-observation reference must cross this boundary explicitly.

## Findings from current staging code

- `OddsMarketSnapshot` stores `provider` and `provider_event_id`, but has no `match_id` foreign key.
- `OddsObservation` carries provider event identity through normalization and cache serialization.
- `ingest_odds()` currently calls `upsert_match()` with the provider's `ext_id`, then writes the legacy `OddsSnap` projection.
- `Match` has a unique constraint on `(league, ext_id)`, plus optional `fixture_id` for API-Football.
- `find_match()` can fall back to same home/away team IDs within a ±14-hour kickoff window. This is useful for legacy reconciliation but is not sufficient evidence for a new immutable provider crosswalk.
- Soccer result ingestion can register an `af-{fixture_id}` ID and later attach `fixture_id`; if an existing odds-created Match is found by fuzzy/time fallback, the original `ext_id` remains. Therefore `Match.ext_id` cannot be assumed to always be the ID of the provider whose odds are being persisted.
- NBA and other provider event IDs may be the original `ext_id`, but that is not a universal invariant.

## Proposed model

Introduce a provider-event mapping table only after a migration review. Candidate fields:

- `id`: primary key.
- `provider`: canonical provider key, non-empty.
- `provider_event_id`: provider-native event ID, non-empty string.
- `match_id`: FK to `matches.id`, RESTRICT on delete.
- `sport`, `league`: scope copied for validation and query/index support.
- `resolution_method`: controlled enum such as `exact_provider_id`, `verified_fixture_crosswalk`, or `manual_review`.
- `identity_evidence_hash`: deterministic hash of the verified event identity evidence.
- `verified_at`, `created_at`: timezone-aware timestamps.
- Unique `(provider, provider_event_id)`; index `(match_id, provider)`.

Do not add a unique constraint on `match_id`: one canonical fixture may legitimately have IDs from multiple providers.

## Resolution policy (fail closed)

1. Exact existing mapping `(provider, provider_event_id)` → Match is authoritative if sport/league and event identity still agree.
2. An exact provider-native ID already stored on a canonical Match may seed a mapping only when provider namespace and source semantics are proven; do not infer this from a bare `ext_id`.
3. A secondary provider ID may be linked only through a separately verified provider crosswalk, using stable provider fixture/team IDs and kickoff/competition checks. Names and ±14-hour proximity alone are not enough.
4. Ambiguous, conflicting, postponed/rescheduled, neutral-site, double-header, or team-ID mismatch cases remain unresolved and are quarantined for review.
5. Never silently reassign a mapping. Corrections require an append-only audit record and explicit review path.
6. Do not create a new Match solely to make an odds event fit; do not mutate historical Match identity during odds persistence.

## Required invariants before implementation

- Provider and provider-event identity are namespaced and stable.
- Match sport and league match the provider event.
- Both provider team IDs resolve to the same canonical home/away teams in the same orientation; neutral-site and home/away reversal rules are explicit.
- Kickoff comparison uses timezone-aware instants and a documented tolerance, accounting for provider corrections and reschedules.
- Event identity changes are represented as audited corrections, not overwritten silently.
- Mapping creation is idempotent and concurrent-safe.
- A snapshot cannot be consumed by a Prediction unless the mapping is verified and its observation cutoff is no later than the Prediction's feature/pricing cutoff.
- Unresolved observations remain in the odds ledger; they are not discarded or forced into Top5.

## Integration sequence

- F1: inventory provider event IDs, canonical Match creation paths, team crosswalks, and event correction behavior for Soccer and NBA.
- F2: implement pure resolver + offline fixtures for exact match, mismatch, ambiguity, reversed teams, reschedule, duplicate provider IDs, and concurrent mapping attempts.
- F3: migration + ORM with unique constraints, restrictive FK, and append-only correction history; test SQLite and PostgreSQL.
- F4: shadow-only mapping of already normalized/cached events, with no provider calls or legacy OddsSnap changes.
- F5: establish snapshot-to-Prediction identity contract (snapshot ID, observation IDs, bookmaker, market, period, selection, line, odds, cutoff, engine/pricing version).
- F6: only then evaluate any Top5 read-path migration. Keep legacy consensus separate from executable bookmaker prices.

## Explicit non-goals

- No automatic fuzzy mapping.
- No runtime/schema/migration changes in this design commit.
- No provider requests, historical backfill, credit spend, or database writes.
- No Prediction/Top5 integration, calibration, staking, deployment, or Cloudflare work.

## Gate exit criteria

Gate F design is complete when the identity source and failure modes are documented. Implementation remains blocked until the resolver's exact evidence sources and provider-specific team/event ID coverage are demonstrated by offline fixtures. This document does not authorize schema or runtime integration.
