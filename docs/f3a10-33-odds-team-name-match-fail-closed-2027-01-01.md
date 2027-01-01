# F3a.10.33 — fail-closed odds team-name matching

**Date:** 2027-01-01  
**Branch:** `staging/p0-security`  
**Status:** PR #16 merged into `staging/p0-security` (merge commit `56aa29ee177e40d660bcd681a850212eb1caad20`); CI #1352 passed for head `dd40cee9a393cac84f3ad57c16eb5b0e14b44f3d`.

## Finding

The odds-to-fixture join in `backend/app/engine/pipeline.py` used the normalized team labels but accepted substring containment in either direction. This could bind a provider event to a different local team when one label is a prefix or substring of another (for example, a senior team and a U21/G League side). A false positive is more damaging than an abstention because it can attach valid prices to the wrong fixture.

## Change

- Keep the existing Unicode/diacritic and known suffix normalization.
- Require exact equality of the normalized home labels and exact equality of the normalized away labels.
- Return no odds match when either side is not an exact match. The existing pipeline then follows its missing-odds/incomplete-evidence path.
- Add regression tests for equivalent normalized labels, distinct substring labels, and the odds lookup abstaining on a similar-but-different team.

## Scope and limits

This is a conservative interim guard for the legacy name-only join. It is **not** a canonical identity system and does not replace an approved provider/product/sport/entity crosswalk. Exact display-name equality is not proof of canonical identity; it only removes unsafe substring acceptance. Provider aliases that do not normalize identically will abstain until a reviewed crosswalk exists.

No ORM, schema, migration, provider, database, backfill, collector, model, calibration, stake, or deployment changes were made. No provider credits were used for this change.

## Next identity gates

1. Preserve `Match.id` and legacy compatibility while designing an additive, namespaced fixture crosswalk.
2. Keep Soccer's API-Football fixture identity scoped to API-Football; do not treat numeric `Match.fixture_id` as globally unique.
3. Keep NBA provider game/team IDs namespaced as text; do not infer a Match mapping from names, date, or arena.
4. Approve provider namespace, lifecycle/review/revocation, venue evidence, license, retention and source precedence before persistence or live mapping.
5. Define and test a pure read-only crosswalk resolution contract with explicit verified/unresolved/conflict/unknown states and as-of semantics. Persistence and integration remain gated on provider governance approval (tracked in PR #17).
