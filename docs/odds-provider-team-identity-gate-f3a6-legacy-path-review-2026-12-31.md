# Gate F3a.6 — legacy Team.api_id provenance path review

Date: 2026-12-31

## Files and paths reviewed

Static review of `backend/app/pipeline.py` on `staging/p0-security`
confirmed the following current behavior:

1. `team_for(db, "SOC", provider_name)` loads existing Soccer team names and
   calls `best_match()`. If a name matches, it returns that canonical Team;
   otherwise it creates a new Team. This is name-resolution behavior, not
   independently verified provider identity.
2. `ingest_results()` calls `upsert_match()` for API-Football fixtures using
   `af-{fixture_id}`, then passes the returned Match's home/away Team IDs and
   API-Football team IDs to `_link_api_team()`.
3. `attach_fixtures()` uses the same `team_for()` name-resolution path,
   attempts to find a Match, and calls `_link_api_team()` for both teams.
4. `_link_api_team()` assigns the incoming ID only when `Team.api_id` is
   empty. If a different ID is already stored, it silently retains the old
   value. It records no conflict, evidence reference, resolution method,
   provider namespace or verification timestamp.
5. `refresh_team_stats()` later consumes `Team.api_id` as the lookup ID for
   API-Football history. Therefore an unproven or incorrectly attached value
   can affect downstream team-stat retrieval, not merely metadata display.

## Risk classification

- **Identity assignment:** high risk; name matching can select a canonical row
  before an external numeric ID is attached.
- **Conflicting ID:** high risk; current helper silently preserves the
  existing value and emits no conflict telemetry.
- **Provenance:** absent in the Team row; a populated `api_id` cannot be
  considered verified from its presence alone.
- **Downstream use:** `refresh_team_stats()` trusts the stored value for
  provider lookups, so provenance gaps can propagate into feature inputs.
- **NBA:** this specific `Team.api_id` path is API-Football/Soccer-specific;
  it must not be repurposed as an NBA/API-Sports crosswalk.

## Safe disposition

1. Keep existing `Team.api_id` values intact as legacy data; do not bulk-clear
   or overwrite them.
2. Treat every existing value as `unknown` provenance until evidence is
   independently reviewed.
3. For any incoming different ID, classify a conflict and quarantine it;
   do not silently overwrite.
4. Do not call API-Football to refresh or validate IDs in this audit.
5. Before runtime changes, add explicit conflict telemetry and a reviewed
   evidence gate, then test both result-ingestion and fixture-attachment paths.
6. Keep NBA provider-team mappings separate and namespaced by provider and
   sport; the NBA crosswalk remains unverified.

## Scope and validation

This is a static source audit only. It does not read a database, contact
providers, mutate runtime code, write mappings, run backfills, or activate
provider calls. The source paths were inspected directly in the staging
branch. Real row counts and real collision counts remain N/D.

This block is documentation-only and does not close F3a.6. The inventory
auditor and its ten tests remain subject to exact-SHA CI completion.
