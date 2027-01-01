# Gate F3a.7 — Provider-team quarantine and conflict policy

Date: 2026-12-31

## Scope

This gate defines a pure, offline decision policy for provider-team identity
links. It does not alter runtime ingestion, Team.api_id, ORM models, migrations,
provider adapters, persisted crosswalks, or Top5. It performs no database or
provider I/O and does not assign IDs.

## Decision states

| State | Meaning | Usable for resolution | Automatic assignment |
|---|---|---:|---:|
| candidate_only | New external ID without independent game-level evidence | No | No |
| legacy_unknown | Existing legacy ID whose provenance is not demonstrated | No | No |
| conflict | Incoming external ID differs from the existing ID | No | No |
| evidence_verified | Non-conflicting mapping with independent evidence gate satisfied | Yes, as evidence input | No |
| rejected | Malformed identity or policy input | No | No |

## Precedence and safety invariants

1. Invalid namespace, canonical ID, provenance status, or evidence flag is
   rejected before any classification.
2. A differing existing provider ID is always conflict. Conflict takes
   precedence over an asserted evidence flag; no overwrite or resolution.
3. Existing legacy values remain legacy_unknown unless both the provenance
   status and the independent evidence assertion are verified.
4. A new ID without verified evidence remains candidate_only.
5. evidence_verified is not permission to mutate storage. It only permits a
   separately reviewed resolver/persistence flow to consume the evidence.
6. The policy never sets auto_assign to true and never returns an assignment
   payload for candidate, legacy, conflict, or rejected states.

The evidence_verified input is a trusted assertion from the caller after the
multi-game evidence gate; this helper does not independently inspect evidence
records. It must not be used to manufacture or bypass that gate.

## Tests

Ten offline tests cover candidate-only behavior, legacy quarantine, conflict,
conflict precedence, verified evidence, existing-link verification, rejection
of a verified label without evidence, unproven legacy values, malformed input,
and required namespace identity.

## Explicit non-goals

No runtime wiring, DB read/write, crosswalk creation, API calls, backfill,
provider credits, changes to Team.api_id, NBA/Soccer namespace merging, PR
merge, deployment, or Cloudflare work.

## Next gate

Before runtime integration, a separate design/review must specify conflict
telemetry and quarantine persistence, establish evidence provenance for real
records, and add integration tests proving that unresolved links cannot feed
team statistics or prediction paths.
