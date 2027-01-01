# F3a.10.47 — Reject malformed player IDs in team-affiliation rows

Date: 2027-01-01
Branch: `nba-affiliation-identity-row-validation`

## Finding

The pure bitemporal `resolve_player_team_affiliation()` validated the requested canonical player ID, but compared each supplied row's `canonical_player_id` directly with it before validating the row value.

Python treats `True == 1` as true. If a caller requested canonical player ID 1, a malformed row with `canonical_player_id=True` could enter the candidate set and be treated as an affiliation for player 1. This violates the resolver's positive-integer identity contract. Floats and numeric strings were also not rejected explicitly at the row boundary (they usually failed to match, but malformed input should not silently look like missing evidence).

## Change

- Validate every affiliation row's canonical player ID as a positive integer.
- Explicitly reject booleans, floats, strings, zero, and negative values.
- Perform the player/sport scope comparison only after validation.
- Add a regression test covering all five malformed forms.

The change is pure/offline and does not alter valid identity resolution, temporal semantics, persistence, or provider behavior.

## Verification boundary

The regression is added to `backend/tests/test_team_identity.py`. Full CI must verify migration, ledger, backend and PostgreSQL concurrency suites against the exact PR head before merge.

## Non-actions

No schema/migration, database access, provider call, credit usage, backfill, model change, calibration/stake activation, deployment, or Cloudflare change.
