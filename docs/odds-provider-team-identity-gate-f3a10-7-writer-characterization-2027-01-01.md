# F3a.10.7 — characterization of Soccer provider-team writers

Date: 2027-01-01

## Scope

This gate adds offline SQLite characterization tests for the existing writer
boundaries. It does not change runtime code, authorize automatic assignment,
connect the shadow observer, persist decision events, or execute provider calls.

Test file: `backend/tests/test_team_link_writer_characterization.py`

## Writers covered

### `backend/app/pipeline.py::_link_api_team`

The tests establish current behavior:

- A positive incoming ID is assigned when `Team.api_id` is empty, without
  provenance evidence.
- A different existing ID is not overwritten.
- The city field may still be populated on a conflicting-ID observation.

The first behavior is a known enforcement gap, not an approved identity policy.
The shadow observer remains disconnected and does not prevent this write.

### `backend/app/engine/historical_backfill.py::_team`

The tests establish current behavior:

- A new SOC team is created with the provider ID.
- A same-name SOC team with a null ID receives the incoming provider ID.
- A same-name team with a different ID raises a conflict and preserves its ID.
- A provider-ID match is reused even if the incoming name has no matching
  canonical-name row. This is current implementation behavior and deserves a
  separate identity-evidence review; the test does not certify the match.

### `_upsert_fixture`

The tests establish current behavior:

- A valid final fixture inserts one match and links both teams.
- A same-name/different-ID conflict does not overwrite the existing ID or
  create the fixture match.
- Equal home/away provider team IDs are rejected before team writes.
- A conflict on the second team can occur after the first new team has already
  been flushed. The helper does not own the transaction; the caller must roll
  back to remove that partial write. This is consistent with the page worker's
  documented caller-owned transaction contract, but callers must preserve it.

## Validation status

- 10 offline characterization tests written, including the corrected import of the legacy `app.pipeline` writer module.
- CI status: pending for the latest test source; no pass is claimed yet.
- Runtime files, schema, migrations, database contents and provider budgets:
  unchanged.
- No historical backfill or provider request was executed.

## Follow-up boundaries

Before runtime enforcement, separately design and test:

1. How legacy IDs are classified and quarantined without silently changing
   existing fixture/team data.
2. How a provider-ID match with an unexpected name is resolved using bounded,
   auditable evidence rather than an implicit name assumption.
3. How all callers guarantee rollback when a later team in a fixture fails.
4. How decision telemetry is persisted atomically without becoming an
   authorization source.

The existing observer remains pure, offline and unwired. No crosswalk is
certified by this gate.
