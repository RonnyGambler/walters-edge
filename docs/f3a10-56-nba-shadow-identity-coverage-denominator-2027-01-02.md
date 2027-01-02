# F3a.10.56 — Correct NBA shadow identity coverage denominator

## Finding

Review of the historical claim-driven shadow runner found that aggregate `team_coverage` used only the teams that had a report. Provider team IDs with unresolved, conflicting, revoked or duplicate canonical mappings were excluded from the denominator. This could overstate identity coverage and, when all IDs were unresolved, report zero requested observations rather than the actual observed population.

## Correction

- The denominator now sums `observed_provider_team_ids` across every requested cutoff.
- The numerator remains the count of comparable team observations.
- Unresolved, conflicting, revoked and duplicate mappings remain excluded from metric comparisons, but stay visible in the coverage denominator and per-cutoff reports.
- Metric deltas remain withheld unless the provider and canonical readers use exactly the same game population.
- `team_coverage` measures comparable metric observations, not merely verified identity mappings. A single verified team cannot be compared if its historical game pairs still contain an unresolved opponent identity.
- `verified_team_mapping_coverage` is reported separately as verified unique team mappings divided by all observed provider team IDs.

## Regression tests

- One unresolved identity among two observed IDs produces 1/2 verified mapping coverage, while comparable metric coverage remains 0/2 because canonical game pairs require both teams to resolve.
- Two unresolved identities produce 0/2 verified mapping coverage and no metric deltas.
- A later cutoff with one newly unresolved identity preserves the earlier cutoff's report and produces 3/4 aggregate coverage across the two cutoffs.
- Existing verified mapping and duplicate canonical identity cases remain covered.

## Safety boundary

Diagnostic-only, read-only historical evaluation. No production model wiring, calibration, stake, migration execution, backfill, deployment, Cloudflare change, or database endpoint change. Real Neon/PostgreSQL history still requires the user to connect the Neon application and provide an authorized database environment through its secure integration.

## Verification

Code and regression tests committed to `nba-canonical-game-identity`. The report now separates verified identity mapping coverage from comparable metric coverage. CI must pass against the exact resulting head SHA before this correction is considered verified.
