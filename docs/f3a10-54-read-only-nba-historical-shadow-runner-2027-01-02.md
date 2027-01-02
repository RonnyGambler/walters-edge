# F3a.10.54 — Read-only NBA historical shadow runner

## Scope

This block prepares the first real-history comparison without wiring the canonical reader into the production NBA model or walk-forward.

## Identity selection

- The runner discovers provider team IDs from existing NBA observation rows for one exact provider, scoped to each cutoff's lookback window and strict observation cutoff.
- At every requested historical cutoff it independently resolves each team identity using both identity-valid time and known-at time equal to that cutoff.
- Only unique verified provider-team to canonical-team mappings are included.
- Unresolved, conflicting, revoked and duplicate canonical mappings are reported and excluded.
- The same provider-game ID must map unambiguously to a canonical match. If two provider game IDs claim one canonical match, the comparison withholds deltas rather than selecting a winner.

## Read-only execution

New CLI: `backend/scripts/run_nba_efficiency_shadow.py`

First inspect available provider coverage:

```bash
cd backend
python scripts/run_nba_efficiency_shadow.py --list-providers
```

Then run a historical window (replace the provider and dates with values reported/selected from the database):

```bash
python scripts/run_nba_efficiency_shadow.py \
  --provider <provider> \
  --start 2025-01-01 \
  --end 2026-12-31 \
  --step-days 30
```

- Uses the existing configured `DATABASE_URL`; no provider API keys or credits are needed.
- Requires PostgreSQL; it opens an explicit `SET TRANSACTION READ ONLY` transaction and always rolls it back.
- Prints JSON to stdout; it does not write reports into the database or change any source rows.
- Default sample minimums are 5 games per team and 30 league games. All thresholds are configurable CLI arguments.

## Tests and verification

- Auto-discovery of persisted provider team IDs and exact verified claims.
- Team claim supersession is resolved separately at each cutoff; a later unresolved event cannot rewrite an earlier cutoff.
- Duplicate provider IDs mapping to the same canonical team are excluded.
- Duplicate provider game IDs mapping to one canonical match withhold team and league metric deltas.
- Existing tests continue to cover exact game-set equality, strict known-at cutoffs, unresolved identities, and multi-cutoff temporal isolation.

## Current access limitation

The connected Supabase account exposes no projects. The backend configuration in this repository uses PostgreSQL `DATABASE_URL` (Neon/Render-style), not a connected Supabase project. Therefore the real-history command is prepared but has not been run against the production/history database in this session. No database credentials are read from repository files or exposed in logs.

## Verification boundary

CI validates the runner's code and the synthetic database tests. It does not provide real-history coverage or predictive-performance evidence. No model, walk-forward, calibration, stake, deployment, migration or Cloudflare activation occurs in this block.

## Supersession interval correction

A successor now hides its predecessor only at identity-valid times inside the successor's own validity interval. A successor whose valid_from is in the future cannot erase the predecessor when reconstructing an earlier date. This preserves both valid-time history and strict known-at history.
