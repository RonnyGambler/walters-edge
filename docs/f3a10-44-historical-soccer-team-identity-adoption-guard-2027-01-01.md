# F3a.10.44 — historical Soccer team identity adoption guard

Date: 2027-01-01

## Audit finding

The normal Soccer ingestion path uses `resolve_team_name()` and refuses ambiguous labels. The bounded API-Football historical writer, `backend/app/engine/historical_backfill.py::_team()`, had a separate identity path: it preferred an exact provider-ID mapping, then looked up an exact raw team name, and otherwise created a canonical Team.

That bypassed the shared normalized-label collision and explicit-alias policy. For example, if both `Manchester City` and `Manchester City FC` exist, an incoming `Manchester City` label could be treated as an exact raw-name match by the historical writer even though the shared resolver correctly classifies the normalized identity as ambiguous. It could also create a duplicate for a known explicit alias when no exact raw-name row existed.

## Change

The historical writer now invokes `resolve_team_name(name, names, threshold=1.0)`:
- Exact normalized labels and explicitly approved aliases can identify a canonical row.
- Fuzzy similarity is deliberately disabled for provider-ID adoption; a similar string is not sufficient identity evidence.
- Ambiguous labels fail closed whether or not the provider ID is already mapped.
- If provider ID and resolved canonical name point to different rows, the writer rejects the conflict.
- An unmatched label can still create a new team, then bind the provider ID.
- Existing provider-ID uniqueness and conflicting-ID protections remain intact.

## Regression coverage

Added tests for:
1. Explicit Brighton alias reuses the existing canonical row and attaches the provider ID.
2. A normalized collision is rejected without creating a new provider mapping.
3. A fuzzy near-match does not silently bind to an existing canonical team.
4. An ambiguous incoming label is rejected even when its provider ID already points to a different row.

Existing historical identity conflict tests remain in place.

## Scope

- No schema or migration changes.
- No provider requests, credits, external database reads, or historical backfills.
- No runtime backfill execution, deployment, or Cloudflare changes.
- This is a code-path hardening change only; it does not alter existing team rows.
