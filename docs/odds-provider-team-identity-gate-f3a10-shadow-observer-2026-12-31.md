# Gate F3a.10.2 — Pure Soccer team-link shadow observer

Date: 2026-12-31
Branch: `staging/p0-security`

## Purpose

Add a pure observer that composes the F3a.9 API-Football Soccer adapter with
the F3a.10.1 bounded event-envelope helper. It models the inputs available at
the two reviewed call-site boundaries without connecting to runtime.

## Files

- `backend/app/providers/odds/team_link_shadow_observer.py`
- `backend/tests/test_team_link_shadow_observer.py`

## Contract

`observe_api_football_soccer_team_link` accepts a canonical team ID, incoming
API-Football team ID, existing legacy `Team.api_id`, a controlled source
boundary and an aware timestamp. It returns a frozen observation containing
the F3a.9 policy decision and, when all event metadata is valid, the F3a.10.1
event envelope.

The observer does not accept an `evidence_verified` flag and cannot manufacture
evidence. New links remain `candidate_only`; existing IDs remain
`legacy_unknown`; differing IDs become `conflict`. Invalid identities are
rejected. Unknown source boundaries or invalid timestamps prevent event
construction.

## Safety boundary

This is a pure, non-mutating shadow component. It performs no DB or provider
I/O, logging, metrics emission, persistence, crosswalk resolution, or assignment.
It is not wired into `pipeline.py`. It does not authorize use of
`Team.api_id` by `refresh_team_stats` or `refresh_injuries`, and it does not
change ingestion behavior.

## Tests

Eleven offline tests cover candidate, legacy, conflict and rejected decisions;
preservation of both IDs; invalid boundaries/timestamps; lack of evidence
promotion; immutability; and explicit call-site boundary tagging.

## Exclusions

No runtime wiring, ORM, migration, DB access, provider calls, backfill, NBA
integration, crosswalk certification, merge, deployment or Cloudflare work.

## Gate status

Implementation and tests are committed as a pure shadow building block.
Runtime enforcement remains disabled and unimplemented.
