# F3a.10.48 — Require one observation version per NBA game pair

Date: 2027-01-01
Branch: `nba-paired-observation-version-guard`

## Finding

NBA team observations are append-only and versioned by provider, game, team, and observed_at. The writer stores the two team rows together at one observation timestamp. However, the as-of reader selects the latest row independently for each provider-team key. The shared pair validator and the efficiency loaders checked reciprocal team IDs and game date, but did not require both sides to come from the same observation timestamp.

That allowed a mixed-version pair: one team's current correction could be combined with the opponent's older box score. This is not a coherent provider observation and could contaminate as-of efficiency inputs.

## Change

- Require both rows in `paired_games()` to have the same UTC-normalized `observed_at`.
- Apply the same guard in both team and league efficiency aggregation paths, which build pairs directly from database rows.
- Add a regression test proving reciprocal rows with different observation timestamps are rejected.

## Scope and compatibility

Valid pairs written by `store_nba_game_observation()` already share one timestamp, so valid stored observations retain existing behavior. The guard only rejects mixed-version or malformed pairs. Provider IDs remain namespaced; no cross-provider merge or canonical identity inference is introduced.

## Verification boundary

The full backend CI must validate the exact PR head, including migration/ledger checks and PostgreSQL concurrency tests. No real provider calls are needed.

## Non-actions

No schema or migration, database access, provider call, credit usage, backfill, model formula, calibration/stake activation, deployment, or Cloudflare change.
