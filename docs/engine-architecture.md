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
