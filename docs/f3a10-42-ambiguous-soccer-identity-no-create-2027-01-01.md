# F3a.10.42 — ambiguous Soccer identity must not create canonical teams

**Date:** 2027-01-01

## Finding

F3a.10.40/41 made `best_match()` return `None` for both genuinely unmatched labels and ambiguous labels (including normalized collisions and tied fuzzy candidates). The canonical writer `team_for()` treated every `None` as a new team and inserted a new `Team` row.

This means the read-side fail-closed behavior could still create duplicate canonical entities when the reason for abstention was ambiguity. It avoided attaching a provider label to the wrong existing team, but did not prevent a second canonical row for the same ambiguous identity.

## Change

- Added `resolve_team_name()`, returning an explicit status: `matched`, `ambiguous`, or `unmatched`.
- Kept `best_match()` as a compatibility wrapper returning a name only for `matched`.
- Updated `team_for()`:
  - `matched`: return the uniquely resolved stored Team.
  - `ambiguous`: raise `ValueError` and do not create a Team.
  - `unmatched`: preserve existing behavior and create a new Team.
- Added a SQLite regression test proving an ambiguous normalized collision raises and leaves the canonical Team set unchanged.
- Added a pure resolver test distinguishing ambiguous from unmatched.

## Scope and limitations

This is intentionally scoped to Soccer's existing name-based resolver. It does not change NBA/NFL/MLB resolution, create identity claims, rename or merge existing teams, or infer aliases. The caller's transaction boundary determines whether a fixture batch rolls back after the raised ambiguity; the important guarantee here is that `team_for()` does not silently add a new canonical team in the ambiguous case.

## Verification

Requires CI on the exact PR head before merge. No provider requests, credits, external database reads, migrations, backfills or deployment.
