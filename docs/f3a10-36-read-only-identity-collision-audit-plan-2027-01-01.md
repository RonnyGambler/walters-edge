# F3a.10.36 — read-only historical identity collision audit plan

**Date:** 2027-01-01  
**Scope:** SQL audit design only. Queries are read-only and must run against a read replica or a read-only transaction. No production data was queried in this block.

## Why this precedes migration

The model inventory shows that external identifiers are not consistently canonicalized:

- `matches.fixture_id` is nullable and has no uniqueness constraint.
- `matches` is unique on `(league, ext_id)`, not on a provider-qualified external key.
- `teams.api_id` is nullable and unique only within `sport`; it is documented as API-Football.
- NBA observations retain provider/game/team IDs as strings but do not reference canonical match/team rows.
- odds snapshots preserve provider event IDs but have no canonical match foreign key.

A migration must not infer mappings from these fields or rewrite historical observations.

## Read-only diagnostic queries

Run each query in a read-only transaction, capture timestamp, database/schema version, row counts and query hash, and store the output as an audit artifact. Never auto-repair rows.

### 1. API-Football fixture ID reused across canonical matches

```sql
SELECT sport, league, fixture_id,
       COUNT(*) AS match_rows,
       ARRAY_AGG(id ORDER BY id) AS match_ids,
       ARRAY_AGG(ext_id ORDER BY id) AS external_labels
FROM matches
WHERE fixture_id IS NOT NULL
GROUP BY sport, league, fixture_id
HAVING COUNT(*) > 1
ORDER BY match_rows DESC, sport, league, fixture_id;
```

This identifies possible duplicate canonical matches or provider-ID reuse. Each result requires manual evidence review; a duplicate is not automatically a data error.

### 2. API-Football team ID collision across teams

```sql
SELECT sport, api_id,
       COUNT(*) AS team_rows,
       ARRAY_AGG(id ORDER BY id) AS team_ids,
       ARRAY_AGG(name ORDER BY id) AS team_names
FROM teams
WHERE api_id IS NOT NULL
GROUP BY sport, api_id
HAVING COUNT(*) > 1
ORDER BY team_rows DESC, sport, api_id;
```

The model has a unique index on `(sport, api_id)`; this query should normally return no rows. It remains useful as a post-migration/integrity check and for identifying drift on legacy databases.

### 3. Same league/external label attached to more than one sport

```sql
SELECT league, ext_id,
       COUNT(*) AS match_rows,
       COUNT(DISTINCT sport) AS sport_count,
       ARRAY_AGG(id ORDER BY id) AS match_ids,
       ARRAY_AGG(sport ORDER BY id) AS sports
FROM matches
GROUP BY league, ext_id
HAVING COUNT(DISTINCT sport) > 1
ORDER BY match_rows DESC, league, ext_id;
```

The existing unique constraint on `(league, ext_id)` prevents multiple rows for an identical pair, but this query documents the existing constraint's scope and detects any legacy drift if the deployed schema differs from the model.

### 4. Historical correction key associated with multiple matches

```sql
SELECT provider, provider_fixture_id,
       COUNT(DISTINCT match_id) AS canonical_match_count,
       ARRAY_AGG(DISTINCT match_id ORDER BY match_id) AS match_ids,
       COUNT(*) AS correction_rows
FROM historical_corrections
GROUP BY provider, provider_fixture_id
HAVING COUNT(DISTINCT match_id) > 1
ORDER BY canonical_match_count DESC, provider, provider_fixture_id;
```

Multiple correction rows for one match are expected. The risk signal is one provider-qualified fixture key associated with multiple canonical matches.

### 5. NBA provider game key appears on multiple game dates

```sql
SELECT provider, provider_game_id,
       COUNT(DISTINCT game_date) AS distinct_game_dates,
       ARRAY_AGG(DISTINCT game_date ORDER BY game_date) AS game_dates,
       COUNT(DISTINCT provider_team_id) AS team_ids
FROM nba_team_game_observations
GROUP BY provider, provider_game_id
HAVING COUNT(DISTINCT game_date) > 1
ORDER BY distinct_game_dates DESC, provider, provider_game_id;
```

This is a review queue, not proof of collision: provider corrections, date conventions, or rescheduled games can explain multiple dates. Team count is included as context.

## Checks deliberately not classified as collisions

- Multiple odds snapshots for one provider event are expected across bookmakers, markets, periods and observation times.
- Multiple NBA observations for one provider game/team are expected across observation timestamps.
- Multiple team_stats rows for one fixture are expected because each team contributes a row.
- Multiple historical corrections for one provider fixture are expected over time.

## Execution contract

1. Obtain a read-only database endpoint and explicit access approval.
2. Record schema revision and database timestamp before running queries.
3. Execute all queries in a read-only transaction with statement timeout.
4. Export results, including zero-row outputs, with hashes and row counts.
5. Review each candidate with source evidence; do not auto-merge, delete or reassign rows.
6. Only after review, design an additive crosswalk migration with unique provider-scoped keys and append-only review history.

No database credentials, production reads, provider requests, credits, writes, backfills or migrations were used in this documentation-only audit.
