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

The active engine's `Data.xg_ok` currently filters TeamStat by team ID, date before
kickoff, 420-day lookback, and non-null xG values. It does not currently join each
TeamStat row back to a completed Match or verify the row's fixture ID, venue, opponent,
source, or agreement with Match status and score. Therefore it is not yet sufficient
evidence that every xG row is a valid completed historical fixture for the team.

The existing xG gate uses the latest ten eligible rows and requires at least five, but
does not check for implausible values or enforce the expected home/away counterpart
row for each fixture. The new baseline module independently rejects duplicate
(team, fixture) observations within its input, but its caller must still construct
that input from verified database joins.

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
