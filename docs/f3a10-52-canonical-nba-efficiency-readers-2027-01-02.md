# F3a.10.52 — Canonical NBA efficiency readers

## Purpose
Add read-only team and league efficiency readers that consume the canonical NBA observation projection rather than resolving provider team IDs inside the calculation.

## Contract
- Every source pair must first pass the canonical observation projection: exact provider-scoped game/team claims, bitemporal claim visibility, reciprocal provider rows, matching observation timestamp and normalizer version, and exact canonical Match participants.
- The team reader associates each source row with its canonical team using the aligned `observation_ids` and `canonical_team_ids` tuples. It does not infer home/away.
- The league reader aggregates unique canonical matches, not provider rows as separate games.
- A match observed through multiple providers is counted once. Current deterministic source selection is lexicographic provider order; provider observations are not averaged or merged.
- Historical cutoff is passed as both `as_of` and `known_at`; later observations or identity claims cannot leak into an earlier calculation.
- Minimum sample thresholds fail closed and return `None`.
- Outputs preserve canonical match IDs, provider provenance, and normalizer versions.
- Existing provider-scoped readers and NBA walk-forward behavior remain unchanged. No model activation, stakes, market edge, or probability calibration is introduced.

## Tests
Added tests for verified canonical team efficiency, league baseline unique-match aggregation, insufficient sample fail-closed behavior, and invalid team/provider scope.

## Boundary
This is a read-only reader layer. It is not yet wired into the main NBA model or walk-forward evaluator. Comparative shadow evaluation is the next step after CI and review.
