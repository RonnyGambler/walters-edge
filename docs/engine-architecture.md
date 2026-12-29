# Sport-specific engine architecture

## Decision

WolfEdge will keep one shared platform and introduce sport-specific prediction engines. The platform continues to own ingestion, persistence, odds snapshots, audit history, calibration provenance, bankroll limits, and operational safeguards. Each sport engine owns its feature definitions, rating model, probability distribution, market mapping, and sport-specific validation.

Initial supported domains are NBA and association football (SOC).

## Why separate the models

NBA points and margins are high-scoring, comparatively continuous outcomes. Soccer goals are low-count outcomes with discrete scorelines. A shared rating scale and a single probability transformation can obscure these differences. Soccer needs goal-intensity features such as xG/xGA and a scoreline distribution; NBA needs pace, offensive and defensive efficiency, possessions, player availability, and a points/margin distribution.

The engines must not share sport-specific coefficients or calibration parameters. They may share interfaces and platform services.

## Proposed boundaries

- Shared platform: provider registry, normalized fixtures, odds, timestamps, persistence, prediction ledger, risk limits, monitoring, and model-version provenance.
- Soccer engine: xG/xGA history, attack/concession strength, home advantage, goal intensities, scoreline probabilities, then market-specific probabilities.
- NBA engine: pace/possessions, offensive and defensive efficiency, rest/travel, player availability, points distributions, then market-specific probabilities.
- Evaluation layer: separate calibration, Brier score, log loss, reliability, market-specific holdouts, and activation gates for each sport.

## Safe migration sequence

1. Add pure, independently testable sport-model modules without changing live decisions.
2. Verify source data semantics and timestamp/fixture joins.
3. Build chronological walk-forward datasets and compare each candidate against the current engine and a no-vig market baseline.
4. Add per-sport calibration with independent minimum sample sizes and holdouts.
5. Shadow-run the new engine and record versioned predictions without stakes.
6. Only replace a live path after review of out-of-sample results and explicit approval.

## Soccer xG baseline status

backend/app/engine/soccer_xg.py is an exploratory baseline. It calculates recency-weighted, mean-shrunk attack and concession ratios and expected-goal values. It is deliberately not connected to the active pipeline and does not generate calibrated betting probabilities. Its tests cover cutoff leakage, duplicate team/fixture rows, minimum history, shrinkage direction, and basic expected-goal behavior.

This baseline is not yet a production-grade football model: it does not adjust for opponent strength through a joint fit, distinguish home/away attack and defense, estimate league-specific priors from a verified competition sample, or model scoreline correlation/overdispersion. Those are required before any production integration.

## Known data-path issue to resolve before integration

The current active recompute_ratings() path builds ratings from final-match goal difference for every sport. Data.xg_ok() only checks that recent xG records exist; it does not pass xG values into those ratings. Therefore the existing xG gate is a data completeness gate, not an xG-based prediction feature.

Also, TeamStat is keyed by (team_id, fixture_id) while Match carries fixture_id for API-Football. Before joining historical xG to matches, verify that each team's API fixture ID is stable, that both team rows refer to the same completed fixture, and that all rows are strictly earlier than the prediction kickoff.

## Non-negotiable validation

- No future data: every feature and rating must be computed strictly before kickoff.
- No silent substitution of goals for missing xG in the soccer model.
- Keep NBA and soccer calibration, thresholds, and model versions independent.
- Require chronological out-of-sample evaluation and a no-vig market baseline.
- Keep stakes disabled until the sport's calibration and provenance gates pass.
- Keep the current engine available as a comparison baseline during shadow evaluation.


## Data-path audit findings (2026-12-28)

The ORM defines `TeamStat` with a unique constraint on `(team_id, fixture_id)`; it stores
`date`, `venue`, `opponent`, goals, xG for/against, and source. `Match` separately
stores an optional API-Football `fixture_id`. The ingestion search results show
`refresh_team_stats` creating TeamStat rows with the API fixture ID and fetching fixture
statistics using that same ID. This is a promising join key, but it is not a declared
foreign key to Match and must be verified in the full function and with persisted samples.

The original `Data.xg_ok` implementation only counted TeamStat rows by team/date and
non-null xG. On 2026-12-28, staging gained `soccer_xg_data.load_verified_team_xg` and
the gate was changed to use it. The loader joins TeamStat.fixture_id to Match.fixture_id,
requires a final SOC match with both scores and a kickoff strictly before the target,
checks the 420-day window, verifies the team's home/away venue and opposing team name,
requires the counterpart TeamStat row with complementary venue/opponent, accepts only
the API-Football source, and rejects missing, non-finite, or negative xG values. Ambiguous
fixture IDs resolving to multiple Match rows fail closed. The gate requires at least
five verified fixtures among the latest ten for each team.

A database-backed test module now covers valid paired history, missing counterpart,
wrong venue/opponent, unverified source, future fixtures, and invalid xG. These tests
have been added but must not be described as passing until GitHub Actions confirms them.
The loader is currently used for the soccer completeness gate; the experimental xG
baseline is still not connected to the prediction calculation.

### Required next data-integrity change

Before wiring the xG baseline into predictions:
1. Build historical observations by joining TeamStat.fixture_id to Match.fixture_id,
   TeamStat.team_id to Match.home_id/away_id, and requiring Match.sport='SOC',
   Match.status='final', both scores present, and Match.kickoff < target kickoff.
2. Verify TeamStat.venue agrees with the team's home/away role and the opponent ID/name
   agrees with the opposing team; reject inconsistent rows rather than guessing.
3. Require both xG fields to be finite, nonnegative, source-verified values. Set sensible
   competition/season bounds only after inspecting provider semantics.
4. Confirm fixture IDs are populated consistently by attach_fixtures and refresh jobs.
5. Add database-backed tests for correct joins, missing counterpart rows, wrong venue,
   wrong opponent, duplicate data, and strict temporal cutoff.

Until those checks are implemented, `Data.xg_ok` must be treated as a preliminary
coverage check, not a verified data-integrity gate. No live engine integration is approved.

## Player-level injury impact audit (2026-12-28)

The repository has a partial injury-impact mechanism, but it is not currently data-backed for the priority sports:

- `InjuryRec` stores player name, position, status, `value`, and optional `backup_value`.
- The legacy `WaltersEngine.adjustments()` gives quarterbacks a starter-minus-backup adjustment and gives other players a capped adjustment based on `value`. The newer `walters_core.players_adj()` also calculates an injury penalty from the difference between player and backup values, weighted by injury status and sport scale.
- The ingestion layer reads those values from `backend/app/data/player_values.json`. At the audited staging revision, the NBA and SOC maps are empty (as are the other sport maps). API-Football injuries default to value 0 when a player's exact name is not present. RotoWire also defaults to 0 for an unmapped player.
- Consequently, the formula can represent different player importance, but the priority sports do not currently have a populated, evidence-based player-value dataset. Missing values become zero-impact rather than a measured replacement-level adjustment.
- The current injury records do not contain stable provider player IDs, expected minutes/starts, role, or a verified replacement identity. The NBA provider path is a licensed/manual integration point; the checked-in local injuries file is empty. Soccer injury ingestion identifies player and team names, but the player-value map is empty and does not provide role or replacement context.
- The active engine reads recent InjuryRec values (36-hour freshness in the newer path); this freshness filter does not solve the missing player-value or availability-probability problem.

### Required design before injury impact can influence live probabilities

1. Use stable player identifiers and team identifiers wherever the provider supports them; name matching alone must not silently attach a value to the wrong player.
2. Estimate player contribution separately by sport. NBA candidates include expected minutes, on/off or adjusted plus-minus style impact, usage, offensive/defensive contribution, and replacement-level minutes. Soccer candidates include expected minutes/starting probability, position/role, xG+xA or chance creation, defensive contribution, and replacement availability.
3. Estimate the replacement effect, not a generic star label: the relevant quantity is the expected team-strength difference between the absent player and the actual likely replacement/rotation.
4. Model availability probabilistically for questionable/doubtful players, and use confirmed-out status only when supported by a fresh source. Avoid treating all status labels as equally certain.
5. Cap and shrink noisy player estimates toward a sport/position prior, account for correlated absences and lineup interactions, and prevent double counting with team ratings or market information.
6. Backtest injury adjustments chronologically against a no-injury baseline and a market baseline. Keep separate NBA and SOC coefficients and require out-of-sample improvement before enabling them.
7. Until stable IDs, usable player-impact data, and validation exist, missing or unmapped player values must be surfaced as missing data; they must not be interpreted as evidence that the absence has zero impact.

This is an audit finding and design requirement, not an implementation claim. No injury-weighting coefficients or player values were activated by this documentation change.

## Continuous quantitative learning and controlled model evolution

WolfEdge is intended to be a quantitative system, not a static collection of betting rules. Each sport engine should follow a repeatable learning loop:

1. Observe: ingest completed results, pre-match features, player availability, market snapshots, and source provenance.
2. Update state: refresh team/player ratings using only information available at the relevant prediction cutoff.
3. Predict: write immutable, versioned pre-match probabilities before kickoff.
4. Score: settle predictions and measure Brier score, log loss, calibration/reliability, market-relative performance, and sample uncertainty.
5. Research: fit candidate parameters on chronological training windows and evaluate on later untouched holdouts.
6. Promote: compare candidate and incumbent versions in shadow mode; require reproducible out-of-sample improvement, adequate sample size, data-quality gates, and explicit review before activation.
7. Monitor: track drift, data-source degradation, calibration decay, and rollback triggers after promotion.

Automation is appropriate for data refresh, rating updates, prediction logging, result settlement, metric calculation, and candidate generation. It is not appropriate for silently changing production formulas, activating a candidate, increasing stakes, or relaxing data gates. Candidate artifacts must remain inactive until independently validated and explicitly approved.

### First implementation step: sport-isolated calibration candidates

`backend/app/engine/sport_calibration.py` adds a pure offline candidate builder for NBA and SOC. It validates and sorts observations chronologically, splits each sport's sample into earlier training and later holdout periods, reports Brier/log-loss before and after calibration, and stores sport plus engine-version provenance. It only marks a candidate eligible for manual review when both holdout metrics improve and the minimum versioned sample requirement is met. It never sets `active=true`.

This is intentionally not yet connected to `walters_core.evaluate` or the live prediction pipeline. The current production calibration loader remains shared/inactive by default; separate live parameter loading, independent engine versions, sport-specific minimum samples, and a shadow evaluation path are subsequent integration work. Existing production prediction rows currently carry the shared engine version, so they must not be misrepresented as already having independent NBA and soccer engine provenance.


### Per-sport calibration candidate pipeline (2026-12-28)

- `scripts/build_sport_calibration_candidates.py` reads settled spread predictions from `ModelPrediction` and partitions NBA and SOC before fitting/evaluation.
- It writes separate `calibration_candidate_nba.json` and `calibration_candidate_soc.json` artifacts under `artifacts/calibration_candidates/` by default.
- Pushes and unsettled rows are excluded. Each sport receives its own chronological train/holdout evaluation and Platt coefficients.
- Current records still share `walters-core-v2`; therefore the script labels them `legacy_shared_engine_predictions`, forcibly marks both candidates inactive/ineligible, and explains that runtime `apply_platt` still loads one global calibration file.
- A sport-specific candidate is not a production calibration. Before activation, production needs independently versioned NBA/SOC engines, sport-aware calibration loading and persistence, a holdout review, and explicit administrator approval.
- Calibration fitting now fails closed when a training or full sample contains only one result class; it leaves the candidate at identity coefficients and inactive rather than crashing or emitting invalid parameters.

### Independent sport-model foundations (2026-12-28)

**Soccer — `soccer-poisson-xg-v1`**
- `soccer_score_model.py` converts pregame expected goals into a normalized scoreline distribution and derives 1X2, over/under 2.5, and both-teams-to-score probabilities.
- It is an independent Poisson baseline. Dixon-Coles low-score correction is deliberately omitted until its parameter can be estimated and evaluated on chronological holdouts.
- The existing verified xG loader can supply team observations, but a production adapter must still compute a competition-specific league xG baseline, construct each fixture's pre-kickoff ratings, persist model-versioned shadow predictions, and compare against market and existing engine. It is not wired into picks.

**NBA — `nba-efficiency-pace-v1`**
- `nba_model.py` projects possessions and team points from pregame offensive/defensive ratings, pace, league efficiency, and explicit point adjustments.
- It does not manufacture team efficiency, pace, home-court, rest, or player values. Those inputs must come from verified, timestamped box-score/player data and be calculated strictly before tipoff.
- Current core Match records contain final scores but do not provide possessions or box-score-derived ORtg/DRtg/pace. The model therefore remains a pure candidate until a reliable NBA data ingestion path and historical as-of dataset exist.

**Shared activation rule**
- Neither candidate is connected to `walters_core.evaluate`, the live prediction pipeline, stake sizing, or production calibration.
- Next work is data adapters and immutable shadow prediction logging, then chronological walk-forward evaluation against the current model and no-vig market baseline. No coefficient or stake change is permitted from in-sample fit alone.


## Immutable shadow prediction ledger (2026-12-28)

A separate `shadow_predictions` table now stores candidate model outputs without
reusing the active `model_predictions` uniqueness key or touching active picks.
Rows are keyed by match, market, and engine version, and retain a strict
pre-kickoff feature cutoff, prediction timestamp, feature snapshot, source
provenance, and optional market snapshot. The writer rejects missing provenance,
non-finite numeric outputs, and feature cutoffs at or after kickoff.

Repeated identical writes are idempotent. A changed prediction under the same
engine version is rejected; model changes require a new version. The ledger has
no stake field and is not consumed by the active selection or staking path.
This step establishes safe storage and auditability only; it does not yet connect
the soccer xG or NBA efficiency model to production data or create real shadow
forecasts. The next stage is a strictly as-of data adapter for soccer first,
followed by a verified NBA box-score/possession data source.


## NBA provider-neutral box-score contract (2026-12-29)

`backend/app/engine/nba_data_contract.py` now defines a read-only normalized
team-game record and derives possessions using FGA + 0.44 × FTA − offensive
rebounds + turnovers. A game contributes only when the provider/game identity
has exactly two reciprocal team rows, both records are final, and the game
date and observation timestamp are strictly earlier than the requested cutoff.
Duplicate team rows, missing counterparts, mismatched opponents, invalid counts,
naive timestamps, and incomplete games fail closed.

The as-of aggregator computes team offensive rating, defensive rating, and pace
from paired box-score observations, and returns no estimate below its explicit
minimum-game parameter. It retains provider provenance and a contract version.
This is a pure validation/calculation layer: it does not call a provider, persist
statistics, choose a data vendor, or connect to the live pipeline. The default
minimum of five games is a research guardrail, not a validated production
threshold.

Before ingestion is enabled, the selected provider must be checked for field
definitions, possession semantics, historical coverage, stable game/team IDs,
correction behavior, rate limits, licensing, retention/display rights, and cost.
Historical backfills must remain progressive by requested team/game windows.


### NBA canonical normalization and progressive history windows (2026-12-29)

`backend/app/engine/nba_ingestion.py` adds a provider-neutral boundary. A
provider-specific client must explicitly map its response into the canonical
game/team fields; the normalizer then requires a stable provider game ID,
exactly two reciprocal team identities, timezone-aware game/observation
timestamps, a completed status, and valid box-score counts. No provider API,
credentials, or vendor-specific field assumptions are embedded in this layer.

The history planner accepts only explicitly requested team IDs and a bounded
date range. It returns at most the configured number of small, newest-first
windows (maximum 31 days per window and 10 windows per call). The caller can
persist each completed window using the existing `HistoricalSyncState`
bookkeeping and resume further back in a later run. This prevents an accidental
league-wide/full-history download.

The adapter and planner are still pure functions. They do not fetch, persist,
or schedule data. Before a real provider client is approved, verify stable IDs,
game status semantics, field definitions, historical depth, correction policy,
licensing/retention/display rights, rate limits, and total cost. The NBA model
remains disconnected from the active prediction pipeline.


### NBA provider research — preliminary decision (2026-12-29)

The provider review does **not** authorize a paid subscription or production ingestion.
It narrows the candidates and records the remaining verification gates.

| Candidate | Verified public capabilities | Cost/access evidence | Main limitation / decision |
|---|---|---|---|
| BALLDONTLIE | NBA games, box scores, team season averages (1996+), game advanced stats (1996+ V1; 2015+ V2). V2 includes possessions, pace, ORtg/DRtg fields, but these are attached to player-on-court records. | Published NBA GOAT tier: USD 39.99/month; advanced stats and box scores require GOAT. | Box-score endpoint exposes player rows and explicitly says it is not a complete roster. Do not sum those rows and call the result a verified team box score. Good secondary/player-data pilot, not yet approved as the sole team-game input. |
| SportQuanta | NBA game/box-score, matchup, team season stats, team defense, play types, shot types, tracking, and archived injury reports. Coverage varies by competition and endpoint. | Public docs advertise a one-time 100-request/30-day trial without a credit card. Paid pricing page could not be verified from the public documentation session. | Stronger documented team/game workflow candidate. Must inspect actual team-stat payloads, season depth, correction behavior, terms and paid quote before selection. |
| Sportradar | Official-source NBA B2B API; on-venue statisticians and in-house data-entry monitoring; game boxscore, schedule, team/player feeds and advanced metrics. | Requires account/API key; commercial pricing is quote-based/not public in the docs reviewed. | Strong data-quality candidate but likely higher-cost enterprise route. Obtain coverage, historical access and rights quote before any commitment. |

**Current recommendation:** do not commit to a paid vendor yet. Use SportQuanta's limited trial, if an account is made available, to inspect one or two explicitly requested teams and a small completed-game sample. In parallel, use BALLDONTLIE documentation as a lower-cost secondary comparison. A provider becomes eligible only after the same sample is reconciled against official NBA box scores, both teams' game rows are complete, stable IDs and timestamps are confirmed, and commercial/display/retention rights are acceptable. Sportradar remains the benchmark option if the lower-cost feeds fail quality gates.

Important source caveats:
- BALLDONTLIE's current terms expressly permit lawful commercial use and model training/backtesting of lawfully obtained data, but say the provider is not the original producer, cannot grant rights held by leagues/teams/other third parties, and supplies best-effort data that may be incomplete, duplicated, stale or corrected. Independent verification remains mandatory.
- SportQuanta documentation says coverage varies by league/source; data reads consume quota; the free trial is a fixed 100-request lifetime allowance over 30 days.
- Sportradar describes its NBA feed as an official-source B2B feed with on-venue statisticians and in-house monitoring. This does not itself settle WolfEdge's redistribution/display rights; those must be confirmed in the contract.

Official documentation reviewed:
- BALLDONTLIE NBA API and plans: https://docs.balldontlie.io/
- BALLDONTLIE terms: https://www.balldontlie.io/terms.html
- SportQuanta basketball: https://docs.sportquanta.com/api/basketball/
- SportQuanta coverage and trial: https://docs.sportquanta.com/coverage/
- SportQuanta rate limits: https://docs.sportquanta.com/guides/rate-limits-and-quota/
- Sportradar NBA API basics: https://developer.sportradar.com/basketball/docs/nba-ig-api-basics

No API key was added, no provider was activated, no subscription was purchased, and no NBA data was downloaded by this research step.
