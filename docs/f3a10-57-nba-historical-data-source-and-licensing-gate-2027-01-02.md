# F3a.10.57 — NBA historical data-source and licensing gate

Date: 2027-01-02
Branch: `nba-canonical-game-identity`

## Objective

Identify a lawful, reproducible source for NBA historical team box scores before loading any real observations into WolfEdge or Neon.

## Sources assessed

### Hugging Face: cbratkovics/nba-game-logs

The dataset card reports 141,454 player-game rows from 2021-22 through 2026-27, with game IDs, dates, team/opponent abbreviations, home/away, points, field-goal attempts, free-throw attempts, offensive rebounds and turnovers. It is published with a CC0 label for the upstream Kaggle packaging, but the dataset README explicitly says it is published for non-commercial personal portfolio use and that the CC0 label does not cover the underlying NBA terms. It is therefore not approved for ingestion into WolfEdge, a betting-oriented product.

The dataset also lacks a historically recorded observation/availability timestamp. Its current snapshot timestamp cannot be backdated to each game without inventing when WolfEdge could have known the final box score. Even if rights were cleared, this dataset would only support retrospective descriptive aggregates or identity/normalizer tests, not historical point-in-time backtests.

### API-SPORTS API-NBA

The provider advertises a free tier with 100 requests per day and endpoints for games, team statistics, teams and player statistics. Its terms state that the provider does not grant a license to publish data in user applications/products and specifically warn that use in betting platforms may require additional rights from relevant leagues, federations or event organizers.

Therefore no API-NBA calls, API-key use, or data ingestion are authorized for WolfEdge until the account holder confirms in writing that the relevant provider terms and third-party rights permit this use. A free request quota is not a data license.

## Required acceptance criteria for a production-suitable historical source

1. Written commercial/betting-product usage rights covering the NBA data fields required by WolfEdge, including historical storage and model training/evaluation.
2. Provider documentation for stable game/team identifiers, endpoint coverage by season, correction semantics and data availability timestamps.
3. A bounded real-data smoke test that records provider request IDs, quota before/after, response hashes and retrieval timestamps.
4. Explicit normalization of team box-score fields required by `NBATeamGameObservation`: points, FGA, FTA, offensive rebounds and turnovers.
5. A known-at timestamp from the provider or an explicitly documented conservative availability policy. Never synthesize historical availability timestamps from game dates.
6. Canonical team and game claims supported by exact provider identifiers and evidence; unresolved identities remain excluded.
7. Read-only shadow execution with exact provider/game population equality before interpreting metric deltas.

## Neon state

- Neon project: `fragrant-voice-54222454`.
- Original branch `production` remains untouched.
- Isolated branch `wolfedge-nba-shadow-staging` created from the original branch.
- The staging branch is currently schema-empty. No migrations, data imports or provider requests have been run against it.
- The organization is on a plan where Neon spending-limit inspection is unavailable; do not assume usage caps can be configured through the connector.

## Decision

Do not import the Hugging Face dataset or call API-SPORTS for WolfEdge until the required rights are confirmed. Keep the isolated Neon staging branch ready. The next quantitative milestone is gated on an approved source and secure API credential, after which run a bounded smoke test, persist append-only observations and identity claims, and calculate historical coverage. No model, calibration, stake, deployment, or Cloudflare activation is implied.
