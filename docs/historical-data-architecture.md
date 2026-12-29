# Historical data store and incremental synchronization

**Status:** Phase B foundation added on staging; provider backfill and incremental workers are not yet active.
**Target branch:** `staging/p0-security`.

## Decision

WolfEdge should treat its relational database as the durable historical source of truth for normalized sports data. External providers should be used for initial backfills, incremental updates, corrections, and genuinely time-sensitive information—not to repeatedly download the same completed history.

This is an incremental-sync architecture, not a promise that providers will never be called again. Providers can correct old results, add delayed statistics, change fixture metadata, or expose previously missing coverage. WolfEdge must reconcile a bounded recent window and support deliberate backfills without re-downloading the entire archive.

## Growth strategy: lazy history plus controlled maintenance

WolfEdge will not bulk-download every sport, competition, team, player, and season at startup. The database should grow progressively through a hybrid policy:

1. **On-demand enrichment:** when a fixture is considered for analysis, inspect the local coverage for its competition and both teams. Fetch only the missing fixtures or required statistics that are within the provider's supported range.
2. **Bounded expansion:** if the local sample is below the model's minimum, extend the historical window in resumable pages and stop once the configured sample/coverage target is met. A deeper full-season backfill is an explicit task, not an automatic prerequisite for every league.
3. **Incremental maintenance:** add newly available fixtures/results and reconcile a bounded recent window for postponements, score corrections, and delayed statistics.
4. **Sport-specific coverage:** keep separate scopes, feature requirements, sample thresholds, and refresh policies for soccer and NBA. Do not assume that a soccer data contract or provider can serve NBA.
5. **Player data only when justified:** persist player identities, participation, and availability only when a reliable provider supplies them and a model actually uses them. Injury/lineup information remains time-sensitive, not permanent truth.

This avoids unnecessary API calls and lets WolfEdge prioritize the leagues and teams it actually analyzes. It must not create selection bias: before comparing teams, the engine checks minimum sample size, date range, source quality, and missingness. If coverage is insufficient, the engine abstains or requests more history; it must not silently treat a thin sample as complete.

The sync ledger is scoped by provider, sport, competition, data type, season, and bounded date window. Multiple windows in the same season therefore have independent cursors and can be filled progressively without resetting completed ranges. On-demand team enrichment must reuse normalized fixture identities; it must never create duplicate match histories. Historical feature queries continue to enforce strict as-of cutoffs.

## Data classes and refresh policy

| Data | Persistence / refresh policy |
|---|---|
| Teams and competition identity | Persist stable internal IDs plus provider IDs; refresh metadata only when missing or changed. |
| Fixtures and completed results | Persist every normalized fixture. Increment from the last successful cursor/watermark; periodically reconcile a bounded recent period for postponements and corrections. |
| Historical team statistics and xG | Persist by team + provider fixture identity. Fetch only missing/incomplete statistics; retry known provider gaps on a slower schedule. |
| Odds | Keep timestamped snapshots separately from match history. Odds are time-sensitive and must not be treated as immutable historical facts. |
| Injuries, lineups, weather, news | Store source timestamp and provenance; refresh according to their short validity windows. Never reuse stale values as current. |
| Model features and predictions | Store immutable, timestamped feature/source snapshots and model version for audit and walk-forward evaluation. |

## Required synchronization control

Use a durable sync-state record keyed by provider, sport, competition, data type, season, and bounded date window. It should record:

- last successful cursor/date or completed interval;
- last attempt and last successful sync timestamps;
- status (never started, running, complete, partial, failed);
- pages/records fetched, inserted, updated, skipped, and rejected;
- provider and schema/normalizer version;
- error summary and retry eligibility.

A sync run must be idempotent. A retry must not duplicate fixtures or statistics. Use provider IDs and stable uniqueness constraints, not team-name matching alone. Persist state only after the corresponding data transaction succeeds; partial page ingestion must be resumable.

## Initial backfill and incremental operation

1. Discover supported competitions/seasons and provider coverage before selecting a historical range.
2. Backfill one competition/season in bounded date windows and provider pagination limits.
3. Normalize teams and fixtures, preserve provider IDs, validate dates, scores, statuses, and home/away identity.
4. Fetch detailed statistics only for completed fixtures where the required records are absent or incomplete.
5. Reconcile counts and sampled records against the provider before marking a season complete.
6. Thereafter request only new/changed fixtures after the watermark, plus a bounded correction window. Re-fetch detail only for records whose required fields are missing or whose source reports a change.
7. Schedule low-frequency audits/backfills for known gaps and provider corrections.

A season is not marked complete merely because a request succeeded. Completion requires verified coverage for the selected provider/competition/date range. Unsupported historical seasons remain explicitly partial/unknown.

## Integrity and modeling safeguards

- Keep raw provider payloads only where permitted and useful for audit; normalized rows must retain provider, fetched/observed timestamps, and a source identifier.
- Distinguish event time (kickoff/stat date) from ingestion time (when WolfEdge received it).
- Never overwrite a valid historical record with null or lower-quality data. Corrections must be explicit and auditable.
- If a provider corrects a final score or statistic, update the canonical record with an audit trail and mark dependent ratings/features for recomputation.
- All model queries must apply strict as-of cutoffs. Historical backfills must never leak information that was unavailable before a past kickoff into a historical prediction.
- A cache is an optimization, not the historical database. Redis/cache expiry must never delete the only copy of historical records.
- External-source licensing, retention, attribution, and commercial-use terms must be checked per provider and dataset before bulk backfill.

## Current implementation audit (2026-12-28)

The current schema already persists `Team`, `Match`, and `TeamStat` records, and the provider registry has a TTL cache that now returns a fresh cached response before calling a provider. This is useful groundwork, but it is not yet a durable historical synchronization system.

Important limitations found in the current ingestion path:

- `ingest_results(bootstrap=True)` requests API-Football results from August of the current season (or season-start approximation), not a complete multi-season archive.
- Normal scheduled soccer result ingestion requests only a short recent interval (currently three days); it does not maintain a per-competition historical watermark.
- `refresh_team_stats` asks API-Football for each relevant team's last ten fixtures and fetches fixture statistics when a team's row has no xG. This is not yet governed by a persistent competition/season sync ledger.
- The provider registry cache is TTL-based and therefore cannot replace durable historical rows or a resumable backfill state.
- The existing verified xG loaders consume stored `TeamStat` rows joined to completed `Match` rows. They do not themselves populate a complete historical archive.
- The shadow prediction ledger stores model predictions and provenance, not the full source history.

Therefore the Premier League example is only partially supported today: WolfEdge can retain records it has ingested, but it cannot yet guarantee a one-time complete Premier League historical load followed by efficient incremental-only updates.

## Phased implementation

### Current progress — Phase B ledger and first resumable fixture worker
- Added ORM model `HistoricalSyncState`, migration `0010_historical_sync_state.py`, and migration `0011_historical_sync_windows.py`.
- The ledger key now includes a bounded date-window identifier, allowing multiple independent slices of the same competition season to be loaded progressively.
- Added `backend/app/engine/historical_sync.py` with scoped state creation, start/finish transitions, counters, retry/error metadata, pagination cursor, timezone-safe watermark comparisons, and monotonic completion watermark.
- Added `backend/app/engine/historical_backfill.py`: one API-Football fixture page per caller-owned transaction, idempotent fixture/team upserts, durable page cursor, and a separate reconciliation step. A completed bounded window can now be deliberately reopened for a fresh correction pass; the reset itself makes no provider call, resets per-pass counters, and then uses the same page/transaction/reconciliation safeguards.
- Added `HistoricalCorrection` and migration `0012_historical_corrections.py`. A changed score on an already-final match now records the prior and corrected score with provider/fixture provenance before updating the canonical match, atomically in the caller's transaction.
- The worker pins the requested date window on the first page and rejects a changed window on resume/reconciliation. It also refuses to certify an empty provider response as a completed history.
- Tests cover page/cursor atomicity, rollback/retry, preserving final scores against incomplete responses, missing stored fixtures, changed windows, empty-history safeguards, independent windows, and idempotent score-correction audit. Provider pages are rejected before writes if they contain missing, invalid, or repeated fixture IDs; the durable manifest also rejects IDs repeated across separate pages before cursor advancement. Reconciliation now compares the exact expected provider fixture-ID set with the exact locally stored API-Football ID set, rather than relying on row counts alone. PostgreSQL locking coverage asserts that a competing worker remains blocked until the first transaction commits.
- This is still a callable staging foundation: no scheduler, on-demand match-analysis hook, production ingestion path, or real Premier League backfill is wired. The exact-ID manifest/reconciliation hardening is awaiting CI on its latest staging commit; do not treat the backfill as production-ready until migrations, SQLite tests, and PostgreSQL concurrency checks pass.

### Phase A — first provider-code audit (API-Football)
Confirmed directly in the current adapter:
- Competition IDs are mapped in code: EPL 39, LaLiga 140, Serie A 135, Bundesliga 78, Ligue 1 61, Champions League 2.
- `season_for(date)` treats July–December as the calendar year and January–June as the prior year.
- `fixtures_between(league, d1, d2, season=...)` now accepts an explicit season and retrieves every page using API pagination metadata.
- The paginated path fails closed when pagination metadata is missing/inconsistent, a page repeats, or fixture IDs duplicate across pages. It caches individual pages and applies the shared daily request budget, allowing already-fetched pages to be reused after a partial run.
- The method still returns a fully collected list; durable page-by-page cursor commits and resumable ingestion are the next worker-level task.
- `last_fixtures(team, n)` is team-wide (not competition/season-scoped) and filters final statuses after retrieval; it is suitable for a recent form window, not a canonical competition archive.
- `fixture_stats(fixture_id)` retrieves one fixture's team statistics; xG is nullable because the API may omit `expected_goals`.
- Request cache TTLs in this adapter are 30 days for fixture statistics, 24 hours for team-last fixtures, 6 hours for date-range fixtures, and 7 days for H2H. This cache is not a completion ledger.
- The daily API-Football request budget is enforced in `_get`; cache hits do not consume a provider request, while failed outbound calls are counted before the request.
- Provider adapter `ApiFootballStats` currently exposes `fixtures_between`, `last_fixtures`, `fixture_stats`, and `h2h`; no historical backfill worker is registered.

Audit conclusion: the adapter now has explicit season selection and strict pagination checks, with regression tests for multi-page retrieval and fail-closed metadata handling. Before Phase C, add page-level ledger checkpoints and transactional fixture upserts. Verify current API plan limits, season coverage, correction behavior, and data-retention/licensing terms against provider documentation before production backfill.

### Phase A — inventory and contracts
- Audit the exact API-Football fixture/statistics methods, provider pagination, season identifiers, response limits, and corrections behavior.
- Confirm production database persistence and provider licensing/retention limits.
- Define competition/season identifiers and normalized coverage rules.

### Phase B — durable sync ledger
- [x] Add a migration-backed sync-state table and service.
- [x] Add transaction-friendly progress recording and monotonic watermark rules.
- [x] Add initial tests for idempotent scope creation, partial/complete/failed runs, and counters.
- [x] Add an initial page-at-a-time fixture upsert/reconciliation worker with transaction-coupled cursors and resume-window validation.
- [x] Add an audit record when a provider changes a previously verified final score; preserve old/new score and provider fixture identity in the same transaction.
- [x] Add an explicit reopen operation for bounded correction passes over previously completed fixture windows.
- [x] Add PostgreSQL row-lock integration coverage for concurrent sync-ledger workers.
- [x] Reject duplicate fixture IDs within a page and prevent cross-page duplicates from being certified complete.
- [x] Add PostgreSQL fixture-worker concurrency coverage proving two workers claim distinct pages under the same sync-state lock.

### Phase C — historical backfill and on-demand enrichment

**Status: first selective soccer statistics worker implemented as a callable staging component; automated scheduling and match-analysis hook remain intentionally disconnected pending full validation.**

The first implementation now exists in `backend/app/engine/fixture_stats_worker.py` with a migration-backed `FixtureStatsSync` table. It selects final local soccer fixtures by competition/season, restricts candidates to API-Football `af-` match IDs with positive provider fixture IDs, skips ambiguous duplicate fixture IDs, supports a strict pregame cutoff and prioritizes the most recent eligible fixtures, requests each fixture once for both teams, rejects booleans masquerading as numeric statistics, preserves valid existing values when the provider returns nulls, validates stored fixture/team/score identity, and records complete, provider-omitted, partial, or failed outcomes. Confirmed provider omissions are retried on a slower seven-day cadence; transient failures use bounded exponential backoff. The worker is callable-only and is not connected to `run_cycle`, a scheduler, or match analysis. SQLite unit tests and a PostgreSQL row-lock contention test have been added. The staging head passed CI with 217 tests (including PostgreSQL concurrency); the additional pregame-cutoff/recent-first selection change is awaiting its own CI run. No live backfill has been started.

The code audit found that `refresh_team_stats` in `backend/app/pipeline.py` currently:
- requests each relevant team's last ten fixtures on every pipeline cycle;
- iterates by team, so the same fixture's statistics can be requested more than once when both teams are in scope;
- uses `xg_for is None` as its main missing-data test, but does not persist a per-fixture statistics cursor or retry state;
- may retry provider gaps on every cycle, while the historical sync ledger is not yet used for TeamStat enrichment.

Worker contract and safeguards:
- Select canonical completed API-Football fixtures from the local `Match` table, deduplicated by provider fixture ID, and process each fixture once per batch—not once per team.
- Fetch only when either side's required statistics are missing/incomplete. Upsert both teams' `TeamStat` rows together, keyed by (team_id, fixture_id), with venue/opponent/score identity checked against the fixture.
- Never replace valid stored values with null or weaker data. Record provider provenance and observation time; distinguish a confirmed provider omission from a transient request failure so retries are controlled.
- Use a separate per-fixture `fixture_stats_sync` ledger with attempts, last/next retry, status, provider-omission marker, and error summary. Commit both TeamStat rows and retry state in the caller-owned transaction. Respect the shared API request budget and bound each invocation.
- Expose a coverage report (fixtures checked, paired xG complete, missing, provider-omitted, failed) to the on-demand analysis path. Insufficient verified samples must still cause abstention.
- Start with the priority soccer competitions and expand history only to satisfy each model's minimum sample. NBA remains a separate provider/data contract.
- [x] Add the callable per-fixture soccer statistics worker and migration-backed retry/omission state; SQLite tests cover paired upserts, null preservation, omission cadence, transient backoff, identity conflicts, and transaction rollback.
- [x] Add PostgreSQL row-lock contention coverage proving two workers do not fetch the same fixture concurrently.
- [x] Pass CI on the hardened worker baseline (217 tests, including PostgreSQL concurrency).
- [ ] Pass CI on the pregame-cutoff/recent-first worker revision before wiring it into on-demand paths. A season-wide archive remains optional and deliberate.

### NBA — advanced data source and independent contract

**Status: source evaluation completed; no provider selected, no key configured, and no NBA ingestion implemented.**

The existing API-Sports adapter is not treated as an advanced-statistics source. The candidate review found:

- **SportQuanta — best documented fit for a low-volume pilot, conditional on plan, licensing, and coverage checks.** Its NBA team advanced box-score endpoint documents per-game team rows with possessions, offensive/defensive/net rating, pace, and opponent counterparts; the endpoint requires a paid stats entitlement and its published docs do not establish the production price. Its developer docs describe a 100-request/30-day trial without a credit card, but reads for per-league data require a paid plan.
- **Sportradar — preferred official-source candidate if commercial terms are viable.** Sportradar identifies itself as the NBA's Official Data Provider and documents team/player statistics, play-by-play, and advanced metrics. API access is authenticated and sold as a B2B service; some feeds require sales approval. Trial availability does not imply production licensing or a suitable price.
- **BALLDONTLIE — useful supplementary candidate, not a complete team-metrics substitute.** Its GOAT tier lists game advanced stats and documents possessions, pace, offensive/defensive/net rating and many player-level metrics from 2015 onward. The published advanced-stat examples are player/game rows, so do not assume this alone supplies the paired team-game advanced rows required by the first NBA engine.
- **NBA Stats API via community wrappers — research/fallback only.** The community `nba_api` documentation exposes team and game advanced endpoints, but this is not a supported official developer API contract; rate limiting, endpoint changes, and cloud-hosting access make it unsuitable as the sole production dependency without a resilience and licensing review.

**Independent NBA ingestion contract (not shared with soccer):**
- Canonical identity: provider + NBA game ID + NBA team ID + season + season type. Store one row per team per completed game and validate the opponent pair before certification.
- Core fields: possessions, offensive rating, defensive rating, net rating, pace, points, rebounds, offensive/defensive rebounds, assists, turnovers, steals, blocks, fouls, eFG%, turnover rate, offensive-rebound rate, and free-throw rate. Keep source-native values and units; do not silently mix official and estimated variants.
- Provenance: provider, endpoint/version, source game/team IDs, fetched/observed timestamps, source update time where supplied, payload/schema version, and raw-response fingerprint or retained payload subject to provider terms.
- Coverage states: complete, partial, provider-unavailable, failed, and ambiguous-identity. Missing values remain null; never convert missing coverage to zero.
- Retry and budget controls: per-game ledger, bounded batch size, exponential retry for transient errors, slower retry for provider omissions, daily/monthly quota awareness, and transactional pairing of both teams' rows and ledger state.
- Progressive history: ingest only the games needed for the NBA model's rolling windows and minimum verified sample. Extend seasons/teams only when an analysis requires them; do not bulk-download the entire archive by default.
- Keep NBA feature engineering, validation, calibration, and shadow predictions isolated from soccer. Require as-of timestamps and chronological out-of-sample evaluation before any model change; no automatic live activation or stake changes.

**Decision gate:** before implementing an adapter, verify a representative set of completed games across regular season and playoffs, paired team coverage, historical depth, corrections policy, rate limits, commercial display/retention rights, and total cost. Then run a read-only pilot and compare returned values with an independent official box-score sample. No provider is currently approved for production.

### Phase D — incremental maintenance
- Replace repeated broad history requests with watermark-based fixture updates and a bounded correction window.
- Fetch missing statistics selectively and retry provider gaps at a controlled cadence.
- Keep live odds, injuries, lineups, weather, and news on their separate freshness policies.

### Phase E — model integration (first shadow path added)
- Added `backend/app/engine/soccer_shadow.py`: explicit pregame cutoff, verified league/team xG loaders, xG ratings, Poisson 1X2 probabilities, provenance snapshots, and write-once stake-free shadow persistence.
- The candidate abstains when the league baseline or either team's verified xG sample is insufficient.
- The league home effect is now shrunk towards neutral using a documented 30-fixture prior-equivalent weight; raw home/away xG means remain separately recorded.
- This is a callable research path only: it is not scheduled, not wired to live picks, and does not set stakes. Latest shadow-path changes were covered by the previously passing CI run; further model validation remains pending.

### Phase E — model integration
- Build ratings and xG baselines from the verified local archive.
- Generate features strictly as-of kickoff and record data coverage/provenance in shadow predictions.
- Compare model outputs and data completeness before any activation.

## Acceptance criteria

The feature is complete only when a second sync of an already complete season makes no unnecessary provider calls; new fixtures are inserted; changed results are reconciled; missing statistics are retried selectively; failed/partial runs resume safely; concurrent runs cannot corrupt watermarks; and historical model queries remain free of future-data leakage.


## Soccer shadow-only enrichment entry point (staging)

The callable `enrich_and_generate_soccer_shadow_prediction` in
`backend/app/engine/soccer_shadow.py` is an explicit, opt-in research entry
point. It is not scheduled and is not called by `run_cycle`, the live
prediction pipeline, endpoints, or stake calculation.

Before creating a shadow candidate it invokes the fixture-statistics worker
with the target match's two internal team IDs, a bounded fixture budget
(default 10, hard maximum 100), and `before=feature_cutoff`. Only completed
API-Football fixtures involving either target team and strictly earlier than
the feature cutoff are eligible. The worker keeps its per-fixture retry ledger,
provider budget handling, and idempotent paired TeamStat writes. Its result is
recorded in the shadow prediction's source snapshot as enrichment provenance.

The wrapper does not commit. The caller owns the surrounding transaction and
must commit both enrichment state and the resulting shadow record together, or
roll back both. Insufficient verified team or league xG coverage still causes
abstention; enrichment success is not a guarantee of a prediction. The
historical loader independently enforces its as-of cutoff.

This is a staging research capability only. It does not authorize live use,
automatic scheduling, calibration activation, or stake changes. Before any
operational invocation, confirm the provider's season convention and the
configured daily API budget for the account.


## Update — NBA observation persistence and first controlled EPL operator (2026-12-29)

### NBA read-only history layer
- Added migration `0014_nba_team_game_observations.py` and ORM model `NBATeamGameObservation`.
- The table is append-only and versioned by provider/game/team/observed timestamp. A provider correction is stored as a later observation; prior versions are retained for historical reconstruction.
- Added `nba_history_store.py`: accepts exactly two reciprocal completed team rows from one provider/game/timestamp, writes within the caller-owned transaction, treats exact repeats as idempotent, and rejects conflicting payloads at an already-used observation timestamp.
- Added `nba_history_reader.py`: requires one explicit provider and an aware as-of cutoff; selects the latest observation known strictly before that cutoff for each provider/game/team, excludes future games and incomplete/non-reciprocal pairs, and does not blend provider feeds.
- These modules are research/data plumbing only. No external NBA provider client, scheduler, live pipeline, or model activation is connected.

### Premier League controlled backfill entry point
- Added `scripts/backfill_epl_history.py` as a bounded operator command over the existing page-at-a-time API-Football worker.
- The command requires explicit season and date range, defaults to one provider page per invocation, caps a run at ten pages, commits each page and its cursor together, and resumes from the durable cursor when rerun with the same scope.
- It refuses to call the provider when `API_FOOTBALL_KEY` is absent. `--dry-run` validates and prints the selected scope without provider calls.
- It is deliberately EPL-only for the first controlled run. LaLiga, Serie A, Bundesliga and Champions League remain later expansion steps after EPL reconciliation and coverage review.
- No real provider backfill was launched by this code change. Before running one, confirm the configured key, remaining API-Football daily budget, provider season coverage, and intended date window. The default one-page cap is intentional.

### Validation update — 2026-12-29
- The latest staging HEAD `5a7c41b1c9c459b8d0a5b33cbbc19a930b06c822` passed both push and pull-request CI runs. The checks include database migrations, ledger validation, backend tests, PostgreSQL concurrency coverage, and the provider-free EPL CLI tests.
- The CLI regression tests confirm that `--dry-run` prints the explicit EPL scope without an API key/provider call and that the hard page limit is rejected before provider use.
- This is code/CI validation only. No API-Football page was fetched and no historical data coverage has been certified.

### Next sequence remains the original project plan
1. [x] Finish CI for the NBA append-only store/as-of reader and the EPL CLI.
2. Run a small, explicitly budgeted Premier League season window, reconcile provider pages against distinct locally stored fixture IDs, and inspect corrections/coverage before extending the range.
3. Wire selective fixture-statistics enrichment into the on-demand soccer analysis path only after its current cutoff/CI gates are green; preserve the existing shadow-only restriction.
4. Expand soccer competitions progressively: LaLiga, Serie A, Bundesliga, then Champions League.
5. Complete an NBA read-only provider pilot only after provider account, licensing, coverage and cost gates are satisfied; compare paired team-game rows against official box scores.
6. Integrate sport-specific engines in shadow, then perform separate chronological OOS evaluation and calibration (Brier, Log Loss, reliability, market comparison). Manual activation remains a final, evidence-gated step.

No edge, profitability, production readiness, or live-stake eligibility is implied by the presence of these data components.


### Provider team identity integrity — 2026-12-29
- The team catalog now enforces a unique `(sport, api_id)` mapping at the database level, closing the concurrent-insert race that application-level duplicate checks alone cannot prevent.
- Alembic migration `0016` checks for existing duplicate non-null provider IDs before creating the unique index. If duplicates are present, migration stops with the conflicting sport/provider ID so mappings can be reconciled deliberately; it does not silently merge or delete teams.
- Multiple teams may still have a null provider ID. The invariant applies only to assigned provider identities and is scoped by sport.
- This is an integrity safeguard only; it does not trigger provider calls or historical backfill.

- Final fixture status and score fields are now validated before any team or match lookup/write. A malformed final response therefore cannot leave partial team aliases, kickoff changes, or match mutations even if a caller catches the validation error and continues its transaction.


### Canonical live and historical soccer fixture identity (migration 0017)

The live soccer sync previously stored API-Football fixture IDs as bare numeric ext_id strings, while the historical backfill used the provider-scoped af-<fixture_id> key. That split could create two local Match rows for one provider fixture. Migration 0017 converts only legacy SOC rows whose ext_id exactly equals their numeric fixture_id; it preflights collisions against an existing canonical key and aborts with both row IDs rather than merging records. Its downgrade is intentionally non-destructive because reverting to bare IDs would reintroduce provider ambiguity.

The live Data._soc_sync path now reuses the historical worker's _upsert_fixture identity and team validation, so both paths use the same provider-scoped key, team mapping checks, score rules, and row locking. Invalid provider fixtures are logged and skipped; they are not inserted under a guessed identity. Regression tests cover migration collision refusal, canonical key reuse, duplicate prevention, and malformed team identity. This remains provider-code validation only: it does not initiate a provider request or backfill during this audit.


### ModelPrediction database invariants (migration 0018)

Migration 0018 adds database-level checks for prediction side/result domains, probability ranges, finite practical odds/edge ranges, and non-negative bounded stake. Any positive stake must also have a calibrated probability, valid decimal odds, a live edge in [5.5%, 13%), and no outlier flag. The migration preflights existing rows and stops with the invalid-row count rather than silently rewriting historical records. Review legacy rows before any production migration if this preflight fails. The ORM carries the same checks so SQLite/unit-test schemas enforce the contract too.
