# Gate F3a.9 — API-Football Soccer team-link decision adapter

Date: 2026-12-31
Branch: `staging/p0-security`

## Purpose

Connect the legacy integer `Team.api_id` boundary to the F3a.7 provider-team
quarantine policy without changing runtime callers or persistence. This is a
pure, API-Football Soccer-specific adapter.

## Namespace and conversion

- Provider namespace is fixed to `api_football`.
- Canonical sport is fixed to `SOC`.
- The legacy incoming/existing `Team.api_id` values remain positive integers
  at the adapter boundary.
- Valid integers are converted to decimal strings only when passed to the
  generic F3a.7 policy.
- Boolean values, zero, negative values, non-integers, unsupported providers
  and non-Soccer sports are rejected.
- NBA/API-Sports identities cannot enter this adapter.

## Decision behavior

The adapter delegates valid inputs to `classify_provider_team_link`:
candidate-only, legacy-unknown, conflict and evidence-verified semantics remain
unchanged. A conflict takes precedence over asserted evidence. Existing legacy
IDs remain quarantined unless provenance and independent evidence are both
verified. Even an evidence-verified result has `auto_assign=False`; it is an
input for a separately reviewed resolver/persistence flow, not permission to
write `Team.api_id`.

## Tests

Twelve offline unit tests cover:
- candidate-only behavior without evidence;
- existing legacy ID quarantine by default;
- differing ID conflict and conflict precedence;
- verified new and existing links without auto-assignment;
- unproven/insufficient legacy provenance;
- strict provider and sport namespace isolation;
- boolean, nonpositive and non-integer ID rejection;
- evidence-flag validation;
- preservation of the explicit API-Football/Soccer boundary.

## Scope and exclusions

No pipeline integration, ORM/schema change, migration, DB read/write, provider
call, backfill, telemetry persistence, crosswalk creation, NBA mapping, Top5
change, merge, deployment or Cloudflare work. Existing `Team.api_id` values
are not rewritten or deleted.

## Next work

Review a separate quarantine/telemetry representation and add runtime boundary
tests before considering changes to `_link_api_team`, `refresh_team_stats` or
`refresh_injuries`. Do not connect this adapter to those call sites in this
gate.
