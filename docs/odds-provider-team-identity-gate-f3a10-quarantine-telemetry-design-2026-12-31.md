# Gate F3a.10 — Provider-team quarantine and append-only telemetry design

Date: 2026-12-31
Branch: `staging/p0-security`
Status: design only; no runtime or persistence implementation

## 1. Objective

Define how WolfEdge should observe and retain provider-team identity decisions
before connecting the F3a.9 adapter to runtime. The design must make unresolved
candidates, legacy IDs, and conflicts visible without silently changing
`Team.api_id`, certifying a mapping, or allowing an audit record to become an
identity crosswalk.

The immediate scope is API-Football Soccer (`api_football`, `SOC`). NBA
provider identities remain a separate namespace and must not be routed through
the Soccer adapter.

## 2. Separate three concepts

These concepts must not be conflated:

1. **Decision event / quarantine telemetry** records that a candidate or
   conflict was observed and what the pure policy decided. It is append-only
   evidence of system behavior, not an authoritative mapping.
2. **Verified provider-team crosswalk** is a separately governed mapping
   created only after the independent multi-game evidence gate (F3a.3) and
   explicit review. Only this record can authorize provider-ID resolution.
3. **Legacy `Team.api_id`** is an existing compatibility field. A non-null
   value remains `unknown` until its provenance is independently established.
   A matching incoming value does not retroactively prove how it was assigned.

A quarantine event must never be queried as though it were a verified mapping.

## 3. Proposed append-only decision event

A future persistence model may use a dedicated table such as
`provider_team_link_decision_events`. Proposed logical fields:

| Field | Requirement |
|---|---|
| `id` | Surrogate primary key |
| `provider` | Required namespace, e.g. `api_football` |
| `sport` | Required canonical sport, e.g. `SOC` |
| `canonical_team_id` | Nullable FK/reference; null when no canonical target is known |
| `incoming_provider_team_id` | Nullable normalized external ID |
| `existing_legacy_provider_team_id` | Nullable observed legacy ID |
| `legacy_field` | Explicit source field, e.g. `Team.api_id` |
| `decision_status` | `candidate_only`, `legacy_unknown`, `conflict`, `evidence_verified`, `rejected` |
| `reason_code` | Stable machine-readable policy reason |
| `source_boundary` | Controlled identifier for call site, not free-form payload |
| `evidence_ref` | Nullable stable reference to independently retained evidence |
| `evidence_hash` | Nullable digest of the evidence manifest, not raw payload |
| `policy_version` | Version of the decision policy |
| `observed_at` | Aware timestamp supplied by the observation boundary |
| `recorded_at` | Database receipt timestamp |
| `event_fingerprint` | Deterministic idempotency fingerprint |

The event must not contain provider API keys, full raw provider payloads,
personal data, injury details, or unbounded error text. Provider IDs and
canonical IDs should be normalized and validated before persistence.

For an existing legacy value with no incoming ID, a future inventory event may
record `legacy_unknown` with the existing ID and source boundary. For a
new incoming ID with no legacy value, record `candidate_only`. When both
exist and differ, record `conflict` and preserve both values as observed;
neither value is overwritten. Invalid namespace or malformed IDs produce
`rejected` telemetry only if the event can be safely normalized; otherwise
emit bounded structured application telemetry without writing malformed
identity fields.

## 4. Idempotency and append-only invariants

- Fingerprint the normalized decision identity: provider, sport, canonical
  target, incoming ID, existing legacy ID, decision status, reason code,
  source boundary, policy version, and evidence-manifest hash.
- Exclude receipt time from the fingerprint so retries of the same decision
  are idempotent.
- A materially different incoming ID, evidence hash, policy version, or
  decision creates a new event; it must not update the prior event.
- Use a unique constraint on `event_fingerprint` and transactional
  insert-or-read behavior for concurrent retries.
- Enforce append-only behavior at the database boundary (UPDATE/DELETE
  triggers or equivalent permissions), following the odds ledger's established
  approach. A table name or ORM convention alone is insufficient.
- Retain events as an audit trail. Corrections are new events with an explicit
  supersession/reference field if needed; never rewrite historical decisions.

The event table is not the source of truth for current link status. Current
authorization must come from the separately verified crosswalk and its
reviewed lifecycle.

## 5. Runtime decision and consumer contract

When integration is later authorized and tested:

- `_link_api_team` may call the pure adapter and emit a structured decision.
- `candidate_only`, `legacy_unknown`, `conflict`, and `rejected` must
  not assign or overwrite `Team.api_id`.
- `evidence_verified` may be passed to an explicit resolver, but still must
  not trigger implicit assignment.
- `refresh_team_stats` and the API-Football branch of
  `refresh_injuries` must require an independently verified crosswalk or
  equivalent verified provenance gate. A non-null `Team.api_id` is not enough.
- If verified identity is unavailable, those consumers must abstain for that
  team and expose a bounded reason/metric. They must not fall back to fuzzy
  names or treat a quarantined ID as verified.
- The Top5 layer must not infer provider identity from this telemetry. Its
  inputs should remain canonical and provenance-gated upstream.

## 6. Operational observability

Recommended bounded counters (tagged only by controlled provider, sport,
decision status, and source boundary):

- `provider_team_link_decisions_total`
- `provider_team_link_conflicts_total`
- `provider_team_link_legacy_unknown_total`
- `provider_team_link_quarantined_consumptions_blocked_total`
- `provider_team_link_verified_resolution_total`

Metrics must not include raw team IDs, names, evidence references, or
unbounded labels. Counts from live DB inventory remain N/D until an authorized
read-only inventory is performed. Zero observed events is not proof of zero
conflicts.

Alerts should be based on sustained conflict rates or blocked-consumption
rates, not a single expected candidate event. Logs should include a stable
event ID/fingerprint when available, but no raw provider payload.

## 7. Failure behavior

- Failure to persist telemetry must not cause an unverified identity to be
  assigned or consumed.
- The safe fallback is to retain the existing legacy value unchanged, block
  the unverified provider-dependent consumer, and emit a bounded operational
  error/metric.
- Do not silently downgrade a persistence failure into permission to proceed.
- Do not let telemetry availability become a prerequisite for accepting a
  verified mapping if the authoritative crosswalk write has its own explicit,
  transactional and reviewed contract; these are separate responsibilities.

## 8. Security, privacy, and data integrity

- Strict namespace: `(provider, sport, provider_team_id)`; never compare
  numeric IDs across providers or sports.
- Restrict write access to the application role that emits decisions and
  read access to operational/audit roles.
- No UPDATE/DELETE by application roles; database-level append-only guard.
- Validate foreign keys and canonical sport compatibility where a canonical
  team is referenced.
- Bound reason codes and source-boundary values to enumerated sets.
- Do not persist raw payloads or credentials.
- Keep Soccer and NBA telemetry/crosswalk namespaces isolated.
- A quarantine event cannot grant resolution rights.

## 9. Implementation sequence after design review

1. Confirm this event contract and choose whether telemetry is DB-backed,
   structured logs, or both. Do not assume a migration is needed before
   deciding operational requirements.
2. Add pure event-normalization/fingerprint helper and offline tests.
3. If DB persistence is justified, add ORM + append-only migration + rollback
   and concurrency tests; do not backfill historical IDs.
4. Add a shadow-only decision observer at the assignment boundary, with
   explicit default-off configuration if it can write telemetry.
5. Add consumer-gate tests proving unverified IDs cannot reach team stats or
   injury ingestion.
6. Review the complete diff before any runtime enforcement.
7. Only then consider enabling the narrow Soccer/API-Football boundary.

## 10. Explicit exclusions in this gate

No runtime wiring, schema/ORM/migration, database reads or writes, provider
calls, backfills, credits, crosswalk creation, mutation of `Team.api_id`,
NBA integration, Top5 changes, PR merge, deployment, or Cloudflare work.

## 11. Gate result

The quarantine/telemetry contract is documented. No persistence model or
runtime enforcement is implemented by this document. Real conflict counts,
legacy unknown counts, and impacted-team counts remain N/D.
