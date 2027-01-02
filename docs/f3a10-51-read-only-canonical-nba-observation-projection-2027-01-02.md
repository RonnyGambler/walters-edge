# F3a.10.51 — Read-only canonical NBA observation projection

Date: 2027-01-02
Branch: `nba-canonical-game-identity`

## Scope

Added `backend/app/engine/nba_canonical_observation_projection.py` as a separate read-only layer. It does not replace or modify provider-scoped NBA efficiency loaders and does not write to source observations, claims, teams, or matches.

## Eligibility contract

1. Select the latest observation known strictly before `known_at` for each exact provider game/team key.
2. Require the game date to fall within the configured lookback and strictly before `as_of`; require final status.
3. Require exactly two reciprocal provider-team rows for the provider/game.
4. Require equal UTC-normalized game date and observation timestamp, plus identical normalizer version.
5. Resolve the provider game and both provider team IDs independently using the bitemporal claim adapter with `identity_valid_at=game_date` and the supplied `known_at`.
6. Require the canonical match's exact participant pair to match both canonical team claims. Any unresolved, revoked, conflicting, or mismatched identity excludes the pair.
7. Emit a derived record containing canonical match/team IDs and original provider/game/version/timestamp/observation-row provenance.

The projection groups by provider game ID only after the query is restricted to one exact provider. It does not combine provider namespaces. The pair has no asserted home/away orientation because the current observation model does not store that field. The two observation rows are sorted by opaque provider team ID, and `canonical_team_ids` is returned in the same order as `observation_ids`; each canonical team ID therefore maps to its exact source observation without inferring home/away.

## Tests added

- Verified pair emits canonical IDs and provenance without changing source-row count.
- Mixed observation timestamps are rejected.
- Mixed normalizer versions are rejected.
- Unresolved team identity is rejected.
- Strict observation `known_at` cutoff is enforced.
- Same opaque IDs from another provider cannot borrow the first provider's identity claims.
- A latest non-final correction does not resurrect an older final observation.
- Source observation provenance is orientation-neutral because the source model has no home/away field.

## Integration boundary

This is a separate read API only. Existing provider-scoped efficiency and league-baseline calculations are unchanged. No consumer is switched to canonical IDs until the projection is validated against representative historical coverage and exact-SHA CI. No backfill, provider call, credit spend, deployment, Cloudflare change, model activation, or stake change is part of this block.


## Timestamp normalization

Caller-supplied `as_of` and `known_at` cutoffs must remain timezone-aware. Timestamps read back from SQLite may be naive because SQLite drops timezone metadata for `DateTime(timezone=True)`; the projection interprets those persisted values as UTC, matching the existing identity-claim adapter contract. This keeps SQLite integration tests and PostgreSQL behavior aligned without weakening caller cutoff validation.
