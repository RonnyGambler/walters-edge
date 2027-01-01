# Gate F3a.10.1 — Pure decision-event envelope and fingerprint

Date: 2026-12-31
Branch: `staging/p0-security`

## Scope

Implements the first non-persistent building block from the F3a.10 design:
a pure, bounded event envelope for API-Football Soccer team-link decisions.
It does not emit logs, write to a database, create a crosswalk, or connect to
runtime call sites.

## Files

- `backend/app/providers/odds/team_link_decision_events.py`
- `backend/tests/test_team_link_decision_events.py`

## Contract

`build_provider_team_link_decision_event` accepts the F3a.9 adapter result,
a controlled source-boundary identifier, an aware observation timestamp,
optional evidence reference/hash, and policy version. It returns an immutable
event envelope or `None` for malformed/unbounded input.

The event contains only normalized identity fields and bounded policy
metadata. Incoming and existing legacy integer IDs are represented as decimal
strings. Raw provider payloads, credentials, team names, and personal data are
not accepted.

The SHA-256 fingerprint is deterministic over the normalized decision
identity and excludes `observed_at`, so retries of the same decision have the
same fingerprint. Incoming/existing IDs, evidence hash, source boundary,
reason/status and policy version are included, so materially different
observations are distinguishable. Evidence reference is metadata and is not
included in the fingerprint; evidence hash is included.

## Tests

Eleven offline tests cover candidate and conflict events, preservation of
incoming/existing IDs, retry idempotency, changed identity/evidence/policy
fingerprints, evidence metadata validation, aware timestamp normalization,
bounded source boundaries, and invalid namespace rejection.

## Exclusions

No persistence, ORM, migration, DB access, logging, metrics emission, provider
calls, backfill, pipeline wiring, consumer changes, NBA handling, merge,
deployment or Cloudflare work.

## Gate status

Pure event envelope and fingerprint helper are written. CI execution is
pending; no runtime telemetry or quarantine enforcement is active.
