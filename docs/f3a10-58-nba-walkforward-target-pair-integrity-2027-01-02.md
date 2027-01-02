# F3a.10.58 — NBA walk-forward target-pair integrity

Date: 2027-01-02

## Finding

The NBA point-accuracy walk-forward selected the latest final observation independently for each provider team, then validated reciprocal team IDs and matching game dates. It did not require the two target-label rows to share the same observation timestamp and normalizer version.

That allowed a corrected row for one team to be paired with a stale opponent row in the evaluation target, even though the pregame feature loaders already enforce coherent paired observations.

## Change

The walk-forward target validator now rejects a target game unless:
- both reciprocal rows have the same UTC-normalized game date;
- both rows have the same UTC-normalized observed-at timestamp;
- both rows carry the same non-empty normalizer version;
- the existing reciprocal team, unique pair, and positive integer score checks pass.

Invalid pairs increment both `invalid_targets` and `skipped`; they are never silently repaired or partially scored.

## Tests

Regression tests cover:
- mismatched target observation timestamps;
- mismatched target normalizer versions.

Existing chronological tests continue to exercise pregame-only feature loading and later corrections.

## Scope and limits

- No provider calls, imported datasets, Neon writes, backfills, model activation, market claims, stakes, deployment, or Cloudflare changes.
- This is an evaluation-integrity improvement, not evidence of predictive performance.
- Synthetic SQLite tests verify deterministic rejection. Real NBA OOS evaluation remains blocked until a licensed source and a defensible availability policy exist.
