# F3a.10.45 — NBA provider identity boundary audit

Date: 2027-01-01
Base inspected: `staging/p0-security` at `9cc7ab8bcd5c8f598fd89d667ac7ae025ec0f183`

## Scope

Read-only code-path audit of NBA game observations, team-efficiency readers, walk-forward evaluation, player observation adapters, and the pure team/player identity resolvers. No provider calls, database reads, backfills, schema changes, or runtime modifications.

## Findings

### NBA team-game history

- `nba_ingestion.normalize_provider_game()` requires a stable provider game ID and two reciprocal provider team IDs. It preserves both as opaque strings and stamps the provider namespace.
- `nba_history_store.store_nba_game_observation()` stores append-only rows keyed by provider, provider game ID, provider team ID, and observation timestamp. It does not attach canonical Team or Match foreign keys.
- `nba_history_reader.load_nba_observations_asof()` requires one explicit provider, optionally filters provider team IDs, and returns reciprocal provider-scoped pairs. It does not resolve canonical teams.
- `nba_efficiency_data` and `nba_walkforward` calculate/evaluate using provider team IDs under one explicit provider. Their current isolation avoids treating IDs from different feeds as the same team, but it does not create a cross-provider canonical identity.

### Team/player crosswalks

- `team_identity.resolve_team_identity()` is a pure bitemporal resolver for exact provider/sport/team-ID keys. It returns verified, unresolved, or conflict.
- `player_identity.resolve_player_identity()` is a pure bitemporal resolver for exact provider/sport/player-ID keys. It returns verified, unresolved, or conflict.
- These resolvers accept caller-supplied rows; no persistence adapter or production NBA ingestion/reader callsite was found wiring them into the NBA game history path.
- `player_observation_adapter` explicitly emits provider-scoped player/team/fixture IDs and states that downstream canonicalization must resolve them. It does not infer canonical IDs.
- `player_context_fusion` requires already-resolved canonical player/team IDs and exact match linkage; it rejects missing or invalid canonical IDs rather than matching by name.

## Risk and current boundary

NBA team efficiency and walk-forward paths are provider-scoped, so they do not currently merge IDs across feeds. The limitation is that NBA historical observations cannot yet be joined safely to canonical WolfEdge Team/Match records or combined across providers without an explicit verified crosswalk. Player observations likewise remain provider-scoped until a downstream bitemporal canonicalizer is supplied.

Do not treat a provider team ID as a canonical Team primary key, and do not infer a cross-provider match from game date, score, or team-name similarity. A future integration must:
1. Load all crosswalk rows for exact `(provider, sport, provider_team_id)` and pass them to the pure resolver without preselecting a winner.
2. Resolve both teams and the provider game to canonical entities using an explicit, separately audited game/fixture crosswalk.
3. Require both team resolutions to be verified and reciprocal before canonical match attachment.
4. Preserve provider/game/team IDs and observation timestamps as immutable provenance.
5. Keep unresolved/conflicting rows available for audit but out of canonical model joins.
6. Resolve player identity and historical team affiliation independently, with bitemporal cutoffs; never infer roster membership from current team.
7. Add tests for provider namespace collision, conflicting crosswalks, temporal changes, unresolved IDs, and cross-provider duplicate games before enabling any join.

## Decision

No runtime change is made in this block. Existing provider-scoped NBA calculations remain isolated. A canonical NBA identity adapter should be a separate implementation after the provider-game crosswalk and storage contract are specified. This is not a reason to add guessed aliases or to reinterpret existing stored IDs.

## Explicit non-actions

- No schema or migration changes.
- No external provider requests or credits.
- No database reads, historical backfills, or bulk jobs.
- No deployment or Cloudflare changes.
- No model, calibrator, or stake activation.
