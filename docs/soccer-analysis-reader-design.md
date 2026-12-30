# SOC analysis evidence reader — read-only design

## Purpose and boundary

The reader is the storage-facing boundary for `analysis.v1` SOC evidence. It may read one
`ShadowPrediction`, its canonical `Match` and `Team` rows, the complete local fixture
crosswalks, `FixtureStatsSync` states, and the paired `TeamStat` observations referenced by
the shadow snapshots. It must not call providers, reserve provider budget, write rows, commit
or roll back a caller-owned session, schedule work, or expose results to live selection/UI.

The existing pure builders remain storage-agnostic. The reader must pass them evidence from
one consistent database snapshot; it must not infer identity or coverage from counts alone.

## Findings from the current schema and worker

- `TeamStat` is unique by `(team_id, fixture_id)`; it has no foreign key to `Match`.
  Therefore a fixture ID alone is not a canonical crosswalk.
- `FixtureStatsSync` is mutable and unique by `(provider, fixture_id)`. The worker updates
  `updated_at` on retries and can refresh `last_success_at` when existing paired rows are
  already complete. A current sync row cannot reconstruct its historical state after it has
  been updated.
- `fixture_stats_worker._upsert_pair` validates both existing rows against canonical team,
  opponent, venue, date, score and source before updating them. The reader must independently
  validate the persisted pair; sync status alone is not proof that both rows still exist or
  remain valid.
- `load_verified_team_xg` additionally requires paired rows, canonical `af-{fixture_id}`
  identity, final scores, reciprocal venue/opponent, API-Football source, finite non-negative
  xG and pre-cutoff `updated_at`. The reader should enforce at least these invariants and
  compare team-history rows with the exact observations frozen in `source_snapshot`.

## Snapshot and transaction policy

Use a dedicated session created by a reader-owned session factory. Do not accept or reuse the
request's mutable `Session`, because the reader must own and close its read transaction without
committing, rolling back, or otherwise changing caller state.

For PostgreSQL, start a transaction and make its first SQL command:

```sql
SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY
```

Only after that command may the reader issue any SELECT. All evidence queries must remain in
that transaction. This provides one MVCC snapshot and prevents a multi-query READ COMMITTED
reader from combining rows observed at different commits.

For SQLite tests, explicitly begin a transaction before the first SELECT. SQLite does not
support PostgreSQL's transaction-level READ ONLY syntax; the reader must still issue SELECTs
only and tests should verify that the session is closed without writes. Other dialects should
fail closed until a snapshot strategy is explicitly implemented and tested.

The reader must not claim repeatable-read semantics merely because a SQLAlchemy Session has
been opened: the PostgreSQL isolation/read-only command must execute before the first read.

## Evidence collection

1. Load the requested `ShadowPrediction`; reject a missing row or non-SOC / non-1x2 row.
2. Load its `Match`, home and away `Team` rows, and every local `Match` carrying the same
   provider fixture ID. Identity is verified only for exactly one canonical local row whose
   `sport`, `fixture_id`, `ext_id == af-{fixture_id}`, league and reciprocal team IDs agree.
3. Read every fixture ID named by the shadow's three provenance domains:
   - home and away team history IDs from `source_snapshot`;
   - league baseline IDs from `feature_snapshot`.
4. For each historical fixture ID, collect all matching canonical `Match` rows, all
   `FixtureStatsSync` rows for the provider/fixture key, and all `TeamStat` rows for that
   fixture. Missing rows remain unknown; duplicate or contradictory crosswalks fail closed.
5. Verify each fixture's canonical match is SOC, final, has scores and the exact API-Football
   external ID. Verify exactly one home and one away `TeamStat` row, tied to the canonical
   local team IDs; reciprocal venue/opponent; score agreement; provider source; date close to
   canonical kickoff; finite non-negative xG for/against; and `updated_at < feature_cutoff`.
6. For team-history domains, compare fixture ID, played-at timestamp and xG values against the
   frozen per-team observations in `source_snapshot`. A mismatch or a row updated after the
   feature cutoff cannot be treated as the historical input that produced the shadow.
7. Keep sync-state evidence separate. A complete sync state is not a substitute for paired
   TeamStat validation. A sync row updated after `predicted_at` remains unknown because its
   prior state cannot be reconstructed.
8. Compose identity, sync coverage and TeamStat coverage without promoting unknown evidence.
   A domain may be complete only when every fixture in that domain passes all applicable
   checks and its minimum count is met.

## Tests required before wiring

- PostgreSQL integration test proves the reader's first statement sets
  `REPEATABLE READ READ ONLY` and that all reads run in the same transaction.
- Concurrent writer test changes or deletes a `TeamStat` / sync row after the reader's first
  SELECT; the reader must return a coherent pre-write snapshot, not a mixture.
- SQLite test proves explicit transaction start and read-only behavior of the reader path.
- Missing/duplicate fixture crosswalk, missing one side of a TeamStat pair, wrong team,
  opponent, venue, score, source, timestamp, NaN/Inf/negative xG and post-cutoff updates all
  fail closed.
- Frozen team observation mismatch must not be marked complete.
- A sync state that is complete but whose TeamStat pair is missing or invalid must not be
  marked complete.
- Reader exceptions must close only the reader-owned session and must not mutate a caller's
  session or transaction.

## Integration gate

The reader must remain disconnected from API routes, schedulers, UI, Top 5, live predictions,
stake logic and provider clients. Do not add migrations or provider calls for this work. Wire
it to the pure adapter only after PostgreSQL snapshot tests and all offline regression tests
pass on the exact PR HEAD.


## Implementation status — 30 Dec 2026

The first isolated reader implementation is in
`backend/app/engine/soccer_analysis_reader.py`, with SQLite-focused tests in
`backend/tests/test_soccer_analysis_reader.py`.

- The reader owns and closes a dedicated session, starts one read transaction, and
  fails closed on database dialects other than PostgreSQL and SQLite.
- PostgreSQL configures `REPEATABLE READ READ ONLY` before its first SELECT.
  SQLite explicitly issues `BEGIN` before reading.
- The reader loads every local `Match` carrying each referenced fixture ID,
  including cross-sport collisions, and checks both persisted `TeamStat` rows
  against the canonical fixture and the frozen team observations.
- The pure coverage builder now binds mutable sync-state timestamps to
  `feature_cutoff`, not merely `predicted_at`. Data updated after feature
  extraction cannot be retroactively used as evidence for that snapshot.
- The reader is not connected to the adapter, API, scheduler, UI or live path.

This is initial implementation work, not a verified integration release. The
SQLite tests and PostgreSQL snapshot/concurrency tests must pass in CI before
claiming the reader is validated. The reader deliberately returns unknown when
the mutable sync ledger cannot prove state as of the feature cutoff, even if a
current row looks complete.
