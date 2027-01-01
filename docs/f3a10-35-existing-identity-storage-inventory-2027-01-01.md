# F3a.10.35 — existing identity storage inventory

**Date:** 2027-01-01  
**Branch:** `identity-crosswalk-read-contract`  
**Scope:** read-only schema audit; no schema changes.

## Findings from `backend/app/models.py`

| Existing model | Current identity fields / constraints | Implication |
|---|---|---|
| `Team` | `sport`, `name`, nullable integer `api_id`; unique `(sport, name)` and `(sport, api_id)` | `api_id` is documented as API-Football, not a general provider namespace. Do not store NBA provider IDs here by inference. |
| `Match` | `sport`, `league`, text `ext_id`, nullable integer `fixture_id`; unique `(league, ext_id)` | `fixture_id` is documented as API-Football. The existing uniqueness omits sport; any future crosswalk must not assume the legacy uniqueness constraint is a complete provider identity key. |
| `FixtureStatsSync` | `provider`, integer `fixture_id`, `match_id`; unique `(provider, fixture_id)` | Provider is namespaced here, but fixture ID is integer and the table is specific to detailed-stat sync. |
| `TeamStat` | `team_id`, integer `fixture_id`, `source`; unique `(team_id, fixture_id)` | No explicit provider namespace in the unique key. Existing rows need source-specific audit before any identity migration. |
| `NBATeamGameObservation` | `provider`, text `provider_game_id`, text `provider_team_id`, text opponent ID | Correctly retains opaque provider IDs as strings, but has no canonical `Match.id` / `Team.id` foreign-key mapping. |
| `OddsMarketSnapshot` | `provider`, text `provider_event_id`, bookmaker and market keys | Provider event identity is preserved in the immutable odds ledger, but it is not linked through a reviewed canonical fixture mapping. |
| `InjuryReportObservation` | text provider player/team/fixture IDs; fetch FK | Namespaced provenance is retained through the parent fetch; no canonical team/fixture FK on the observation. |
| `HistoricalCorrection` | `provider`, text `provider_fixture_id`, `match_id` | Correction evidence is provider-stamped, but this is an audit table, not a reusable crosswalk. |

## Design consequences

1. The proposed crosswalk should use opaque text external IDs and explicit provider namespaces for both Soccer and NBA.
2. Internal targets should be typed (fixture/team) and reference the existing canonical internal IDs without changing `Match.id` or `Team.id`.
3. Do not retrofit `Team.api_id`, `Match.fixture_id`, `Match.ext_id`, or odds event IDs into one shared namespace.
4. Before adding constraints, audit existing duplicate and ambiguous rows by sport, league, provider and external ID. Never silently repair them during migration.
5. A future migration should be additive, reversible where practical, and should not rewrite append-only observation ledgers.
6. The pure resolver in `identity_crosswalk.py` remains disconnected from collectors and evaluators until governance approval and a migration plan are reviewed.

## Open decisions

Provider namespace registry; who can verify/revoke; evidence requirements for fixtures vs teams; source precedence; license/retention; review and correction workflow; handling of pre-existing ambiguous records. These decisions remain unapproved and are intentionally not encoded as defaults.
