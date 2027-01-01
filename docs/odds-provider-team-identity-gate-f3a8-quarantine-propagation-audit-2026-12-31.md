# Gate F3a.8 — Quarantine propagation and legacy consumer audit

Date: 2026-12-31
Branch reviewed: staging/p0-security

## Purpose

Determine whether the F3a.7 pure quarantine policy protects ingestion and downstream consumers. This is a source-level audit only. No runtime, ORM, migration, provider, or database changes are made.

## Confirmed source paths

### 1. Candidate creation and canonical team selection

pipeline.py::team_for:
- Soccer uses best_match(name, names) against canonical Team names and can return a Team before provider identity is independently established.
- Non-Soccer paths use sport-scoped short-name lookup/creation.
- This is name-based canonical selection, not a verified provider-team crosswalk.

pipeline.py::upsert_match:
- Resolves home/away via team_for, then uses find_match.
- find_match first checks (league, ext_id) and then can fall back to exact ordered canonical home/away IDs within a ±14-hour kickoff window.
- This fallback is not a provider-team identity proof and must not certify team links.

### 2. Legacy API-Football assignment path

pipeline.py::_link_api_team:
- Reads Team by canonical ID.
- If incoming api_id is truthy and Team.api_id is empty, assigns it directly.
- Does not invoke F3a.7 policy, F3a.3 multi-game evidence audit, or persist provenance.
- If an existing ID differs, it silently leaves the old value unchanged; no explicit conflict record is emitted.

Callers confirmed in source:
- attach_fixtures links home/away IDs after name-based team lookup and match lookup.
- ingest_results links IDs after upsert_match for finished Soccer fixtures.

This means F3a.7 currently implements a standalone policy helper but does not gate these legacy assignment call sites.

### 3. Downstream consumers

pipeline.py::refresh_team_stats:
- Selects Soccer teams from matches and calls ApiFootball.last_fixtures(team.api_id, 10) whenever Team.api_id is present.
- Uses the same ID to identify the team's home/away side in returned fixtures and to request fixture statistics.
- There is no provenance-state check before the ID is consumed.

pipeline.py::refresh_injuries:
- For API-Football Soccer injury rows, requires positive provider team/player IDs and performs exact lookup by (Team.sport == SOC, Team.api_id == team_api_id).
- It does not read an explicit provenance state. Exact equality is safer than fuzzy name matching, but an unproven legacy api_id can still resolve.

Other reviewed paths:
- recompute_ratings uses canonical Match team IDs and final results; it does not directly consume provider team IDs.
- Top5 candidate construction reads canonical Match/Team and Prediction/OddsSnap data; it does not directly read Team.api_id. However, upstream team-stat and injury ingestion can influence prediction inputs.

## Risk assessment

| Risk | Evidence | Severity |
|---|---|---|
| New API-Football IDs can be assigned without F3a.7 policy | _link_api_team call sites | High |
| Existing legacy IDs have no explicit provenance state | Team.api_id only | High |
| Different incoming ID is silently ignored rather than quarantined/telemetried | _link_api_team | High |
| Unproven Team.api_id is consumed for last-fixture statistics | refresh_team_stats | High |
| Unproven Team.api_id can resolve injury rows by exact equality | refresh_injuries | Medium/High |
| F3a.7 is not a runtime enforcement boundary | No import/call in pipeline | High |

No actual collision counts, unknown-provenance counts, or impacted-team counts can be claimed without an authorized read-only database inventory. Those values remain N/D, not zero.

## Recommended implementation sequence (not performed)

1. Design a quarantine/telemetry representation that preserves existing Team.api_id values without treating them as verified. Do not rewrite legacy history.
2. Add a pure adapter at the _link_api_team boundary that calls the policy and returns a structured decision; do not mutate Team.api_id for candidate, legacy_unknown, conflict, or rejected decisions.
3. Make conflict decisions observable through a separately designed append-only audit/quarantine store or structured telemetry. Avoid logging sensitive payloads.
4. Gate refresh_team_stats and the API-Football branch of refresh_injuries on independently verified provenance, not mere non-null api_id.
5. Add tests at each call boundary: candidate does not assign, conflict never overwrites, legacy unknown cannot feed statistics/injuries, verified link can be consumed, and unrelated provider/sport namespaces remain isolated.
6. Only after those tests and a reviewed diff, consider a narrowly scoped runtime change. No ORM or migration is assumed until telemetry/persistence requirements are settled.

## Non-goals and guardrails

- No DB reads/writes, schema changes, migrations, backfills, or provider API calls.
- No real crosswalk is certified by this audit.
- No automatic assignment, conflict overwrite, or legacy ID deletion.
- No NBA mapping reuse from API-Football; Soccer and NBA namespaces remain separate.
- No merge, deploy, main-branch change, or Cloudflare migration.

## Gate status

Source-level propagation audit: complete.
Runtime enforcement: not implemented.
Real identity inventory: N/D.
