# Gate F3a.2 — namespaced provider-team identity resolver

Date: 2026-12-31

## Scope

This gate adds a pure offline contract for resolving provider team IDs to
canonical `Team.id` values. It is groundwork only: no ORM table, migration,
pipeline integration, provider call, backfill, or database write is included.

## Identity key

The only provider-side identity key is the exact tuple:

`(provider, sport, provider_team_id)`

The canonical target is `(canonical_sport, canonical_team_id)`. A provider
team ID is not globally unique. The same numeric/string ID from API-Sports,
API-Football, The Odds API, or another source must never be treated as the same
team without an independently verified mapping.

Names, abbreviations, cities, and display labels are metadata only. A provider
renaming a team does not alter the identity key; a name match cannot create or
repair a mapping.

## Pure resolver

Added `backend/app/providers/odds/team_identity_resolution.py`:

- `ProviderTeamIdentity` represents one namespaced external team identity.
- `VerifiedProviderTeamMapping` carries a canonical team target and explicit
  verification method/evidence reference.
- `resolve_provider_team()` validates the full mapping inventory before lookup.
- Missing mapping is rejected; duplicate namespace keys are ambiguous, even if
  duplicate rows point to the same canonical team.
- Invalid IDs, absent evidence, malformed inventory, and canonical sport
  conflicts fail closed.
- No fuzzy matching, name inference, database access, or provider I/O.

## Offline tests

Added `backend/tests/test_provider_team_identity_resolution.py` with 11 tests:
exact resolution, provider namespace collision, sport namespace collision,
duplicate and conflicting mappings, missing IDs, malformed inventory,
canonical sport conflict, name-independence, exact provider casing, and
non-iterable input.

These tests are written but have not yet been reported as executed by CI.

## Existing integration boundaries

- Soccer `Team.api_id` remains specifically API-Football identity. This gate
  does not repurpose it.
- API-Sports NBA team IDs are preserved by the adapter but are not yet mapped
  to canonical Team rows.
- NBA team-game history remains provider-scoped and append-only. Its existing
  provider/game/team observations do not by themselves establish a canonical
  `Team.id` crosswalk.
- The resolver does not prove any real provider mapping. Mapping rows must be
  created only from independently corroborated offline evidence.

## Exit criteria for the next gate

Before ORM persistence or wiring `ingest_results()`:

1. Build an offline evidence inventory for Soccer API-Football and NBA API-Sports
   with source fixture/game IDs and both provider team IDs.
2. Demonstrate each proposed provider-team → canonical-Team mapping against
   multiple independent games, checking home/away consistency and sport.
3. Quarantine missing, duplicate, conflicting, renamed-but-unverified, or
   one-to-many mappings.
4. Define correction history and database uniqueness/append-only guarantees.
5. Add integration tests for the eventual resolver/store transaction before
   connecting any result ingestion path.

No provider budget, credits, backfills, live models, stakes, main branch,
merge, deployment, or Cloudflare infrastructure were touched by this gate.
