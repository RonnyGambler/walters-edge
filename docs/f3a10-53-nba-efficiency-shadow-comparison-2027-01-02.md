# F3a.10.53 — NBA efficiency shadow comparison

## Purpose

Add a diagnostic-only harness to compare the existing provider-scoped NBA efficiency readers with the new verified canonical readers at an identical historical cutoff.

## Comparison contract

- Caller supplies explicit reviewed pairs of `(provider_team_id, canonical_team_id)`; the harness performs no name matching or identity inference.
- Provider team, provider league, canonical team, and canonical league readers receive the same UTC-normalized cutoff.
- Canonical readers receive the same provider scope; by default this is the single comparison provider.
- Team outputs compare offensive rating, defensive rating, and pace. League outputs compare offensive rating and pace.
- The report includes sample sizes, missing-sample coverage, per-team signed deltas, and mean absolute team deltas.
- A multi-cutoff wrapper sorts unique UTC cutoffs and aggregates team coverage and mean absolute deltas across the requested historical window. Each cutoff is evaluated independently.
- Missing samples remain missing. The harness never imputes, substitutes, or treats an unavailable canonical result as a zero delta.
- A late observation correction at or after the cutoff is excluded by both paths.
- The output is diagnostic only. It does not call `project_game`, change NBA walk-forward, alter a production prediction, calculate edge/stake, or activate a model.

## Tests

- Identical source data produces zero team and league deltas.
- Unresolved canonical identity is reported as a coverage gap, without fallback.
- Late corrections beyond the shared cutoff do not change either side of the comparison.
- Multi-cutoff evaluation excludes a correction at the earlier cutoff and includes it only at a later cutoff when it becomes knowable.
- Naive cutoffs, empty mappings/scopes, duplicate provider IDs, and invalid canonical IDs are rejected.

## Verification boundary

This block adds a pure orchestration/read-only comparison layer. It does not run a historical production evaluation or claim that the canonical source is superior. Exact-head backend CI must pass before treating the harness as verified.


## Exact-population gate (F3a.10.54)

- The comparison now requires exactly one identical provider on both paths; cross-provider canonical aggregation is rejected for this pairwise comparison.
- Before computing team deltas, the harness maps verified canonical match IDs back to that provider's opaque game IDs using the same as-of projection.
- Metric deltas are emitted only when both readers used exactly the same provider-game ID set. Equal sample counts alone are insufficient.
- If an identity is unresolved or a game is excluded by canonical eligibility, coverage remains visible and metric deltas are withheld (`None`) rather than comparing different populations.

- The exact-game-population requirement applies to league baselines as well as team metrics; league deltas are withheld when the two readers do not use the same provider-game set.
