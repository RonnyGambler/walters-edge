# F3a.10.12 — Team.api_id reader and shadow-boundary audit

Date: 2027-01-01

## Scope

Read-only inspection of backend/app/pipeline.py, backend/app/views.py,
backend/app/engine/pipeline.py, and the F3a shadow observer/adapter.
No runtime, schema, migration, provider, or database changes.

## Reader inventory

1. refresh_team_stats reads Team.api_id and passes it to
   ApiFootball.last_fixtures; it compares returned home_api_id to the
   stored value and uses it to select fixture statistics.
2. refresh_injuries resolves Soccer provider rows by exact
   (Team.sport='SOC', Team.api_id=team_api_id). It rejects the entire
   prepared batch if an ID is invalid or unmapped, preserving the old
   injury snapshot. This is fail-closed for missing mappings, but exact
   equality alone does not establish provenance.
3. views.h2h reads home.api_id and away.api_id to form an API-Football
   H2H cache key and makes a provider request when both values are present.
   There is no provenance check before provider consumption.
4. engine.pipeline.Data._soc_sync consumes provider fixture IDs through
   historical_backfill._upsert_fixture and then reads Team IDs for fixture
   assembly. The F3a observer is not invoked by this path.

## Shadow boundary

observe_api_football_soccer_team_link is pure and always classifies with
provenance_status='unknown' and evidence_verified=False. It cannot certify
a crosswalk or authorize an assignment. The observer is not wired into any
of the above readers or writers. No event persistence or metrics are active.

## Enforcement implications

- A future verified crosswalk needs a separately governed source of
  provenance and explicit review; the current legacy Team.api_id field
  cannot be treated as self-authenticating.
- refresh_injuries already abstains on missing exact identity and should
  retain its batch-preservation behavior while its lookup is changed to
  require a verified crosswalk.
- refresh_team_stats and h2h must abstain when provenance is unknown or
  conflicting; they must not infer identity from a matching integer alone.
- Any compatibility rollout must distinguish verified, legacy_unknown,
  candidate_only, conflict, and rejected states without deleting legacy
  data or silently assigning new IDs.

## Next gate

Design a read-only crosswalk repository/interface and test every consumer
against each identity state. Keep it disconnected from live writes until
the source of verification and transaction semantics are approved. Do not
create real crosswalks or query providers in this gate.

## Status

Audit complete; no runtime changes. No provider calls, backfill, credits,
Cloudflare work, merge, or deployment.