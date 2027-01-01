# F3a.10.42 — ambiguous Soccer identity must not create canonical teams

**Date:** 2027-01-01

## Finding

F3a.10.40/41 made `best_match()` return `None` for both genuinely unmatched labels and ambiguous labels (including normalized collisions and tied fuzzy candidates). The canonical writer `team_for()` treated every `None` as a new team and inserted a new `Team` row.

## Change

- Added `resolve_team_name()`, returning an explicit status: `matched`, `ambiguous`, or `unmatched`.
- Kept `best_match()` as a compatibility wrapper returning a name only for `matched`.
- Updated `team_for()`: matched reuses the stored row; ambiguous raises and does not create; unmatched preserves the existing creation path.
- Added SQLite and pure resolver regression tests.

## CI failure and correction

The first CI attempt on the PR head failed during test collection because the edited `backend/app/pipeline.py` no longer contained the existing `upsert_odds()` helper. This was a source-file preservation error, not a test assertion failure.

The pipeline module has now been restored from the PR base commit and the narrowly scoped `team_for()` change reapplied. Existing pipeline functions, including `upsert_odds()`, are preserved. The corrected head must pass the full CI suite before merge.

## Scope and limitations

This is scoped to Soccer's existing name resolver. It does not change NBA/NFL/MLB resolution, create identity claims, rename or merge existing teams, or infer aliases. The caller's transaction boundary determines whether a fixture batch rolls back after the raised ambiguity; the guarantee here is that `team_for()` does not silently add a canonical team in the ambiguous case.

No provider requests, credits, external database reads, migrations, backfills or deployment.
