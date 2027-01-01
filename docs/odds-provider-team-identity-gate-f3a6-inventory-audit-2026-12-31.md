# Gate F3a.6 — provider-team collision and provenance inventory audit

Date: 2026-12-31

## Scope

This gate adds a pure, offline audit over a supplied provider-team link inventory.
It does not query a database or provider, create mappings, change `Team.api_id`,
write crosswalk rows, or modify the ingestion path.

The inventory contract is intentionally namespaced by the exact key
`(provider, sport, provider_team_id)`. Numeric IDs from different providers
or sports are independent and must never be compared as if globally unique.

## Classification

- `conflicting_targets`: one exact provider namespace key points to more than
  one canonical Team ID. Manual quarantine; never majority-vote or overwrite.
- `duplicate_namespace_key`: the same namespace key occurs more than once,
  even if the target is identical. Duplicate source rows require review.
- `unproven_link`: provenance is `unproven` or `unknown`; a stored value is
  not evidence of identity.
- `multiple_external_ids_for_canonical_team`: more than one external ID in
  the same provider/sport namespace targets one canonical Team. This may
  represent provider renumbering or an alias history; it is review-only and
  is not automatically treated as a collision.
- `clean`: no duplicate namespace key, conflicting target, provenance gap or
  multiple-ID condition exists in the supplied inventory.
- `rejected`: malformed records, invalid IDs/status, or verified rows without
  an evidence reference.

## Evidence and limitations

A `verified` inventory row must carry an evidence reference. This helper does
not independently validate the referenced artifact; the existing F3a.3
game-level evidence auditor remains the policy gate for multi-game evidence.
The helper is an inventory consistency check, not a source of truth.

No real database inventory or provider payload was available/queried in this
gate. Consequently, real collision counts, real unproven-link counts and
verified crosswalk coverage remain **N/D**, not zero. The tests use synthetic
records only.

## Soccer and NBA application

- Soccer API-Football IDs remain distinct from any other provider's IDs.
- NBA API-Sports IDs remain distinct from The Odds API event/team naming.
- No mapping is inferred from names, aliases, cities, numeric coincidence,
  schedule proximity, or matching numeric IDs across namespaces.
- Existing `Team.api_id` values remain legacy/unproven unless independently
  backed by reviewed game-level evidence.
- Any conflict is quarantined for manual review. No automatic reassignment.

## Implementation and validation

Added:
- `backend/app/providers/odds/team_link_inventory_audit.py`
- `backend/tests/test_provider_team_link_inventory_audit.py`

Ten offline unit tests cover clean inventories, conflicting targets, duplicate
namespace keys, unproven/unknown provenance, multiple external IDs for one
canonical team, cross-provider and cross-sport numeric-ID isolation, invalid
boolean IDs, missing evidence references, and malformed input.

The tests are committed but must be confirmed by GitHub Actions for the exact
test commit before this gate is considered CI-verified.

## Non-actions

No ORM/schema/migration changes; no database reads or writes; no provider calls,
credits, backfills, runtime integration, crosswalk persistence, Prediction,
Top5, model, calibration or stake changes; no main, merge, deployment or
Cloudflare infrastructure changes.
