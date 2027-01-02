# F3a.10.59 — Provider source registry and activation gate

Date: 2027-01-02
Branch: `provider-source-acceptance-gate`
Status: design/contract only; no provider is approved for production ingestion.

## Objective

Turn the provider research into a deterministic acceptance contract. A free quota is not a data license, and a provider's permission to use its API does not automatically clear rights held by leagues, teams, bookmakers, data originators, or other third parties.

This change records source decisions only. It does not add API clients, credentials, database tables, imported observations, backfills, or live provider calls.

## Candidate register

| Sport / domain | Candidate | Free access observed | Current disposition | Main limitation / gate |
|---|---|---:|---|---|
| Cross-sport odds | The Odds API | 500 credits/month | Conditional candidate for bounded current-odds shadow | Free tier has no historical odds. Terms permit commercial display/derived analytics under stated restrictions; do not resell raw feed. Confirm exact sports/markets and current account quota before use. |
| NBA, NFL, MLB, EPL basic schedule/entity discovery | BALLDONTLIE | Free basic endpoints; 5 req/min | Conditional candidate for metadata only | Free tier excludes many statistics endpoints. Provider terms permit lawful commercial/betting uses but cannot grant underlying league/third-party rights. NBA official terms are restrictive; do not treat BDL terms as NBA rights clearance. |
| NFL historical stats / play-by-play | nflverse | Public datasets | Preferred historical research candidate, dataset-by-dataset | Most datasets CC BY 4.0; FTN datasets CC BY-SA 4.0. Verify each release's license and upstream rights; exclude CC BY-SA from proprietary product unless share-alike obligations are intentionally accepted. |
| Soccer fixtures/results supplement | OpenLigaDB | Free API | Conditional auxiliary source | ODbL 1.0 attribution and share-alike obligations for publicly distributed modified database; community-entered data, no guaranteed accuracy or immutable history. Not sole settlement authority. |
| Cricket future expansion | Cricsheet | Public downloads | Future candidate only | ODC-By / CC BY 4.0 attribution; historical ball-by-ball downloads, not a complete live feed. |
| Soccer | football-data.org | Free tier, 12 competitions, 10 calls/min | Hold | Attribution and IP-rights requirements; no clear express betting/commercial permission in reviewed public terms. Obtain written clarification. |
| Soccer event data | StatsBomb Open Data | Selected public competitions | Research-only hold | Public research data and attribution guidance do not establish commercial betting-product rights. Obtain written authorization before product use. |
| Multi-sport | API-Sports / API-Football / API-NBA | Free quotas advertised | Rejected for production pending written license | Provider terms do not grant publication/product rights for competitions and warn that betting use may require rights from leagues/federations/event organizers. |
| NFL/NBA/MLB/NHL etc. | SportsDataIO Discovery Lab | Free research access | Research-only hold | Discovery Lab is non-commercial; commercial access is quoted. Free trial may use scrambled data. |
| Multi-sport odds | TheRundown | Free delayed feed | Rejected for public product on free tier | Free tier is internal/personal use; commercial display requires paid plan. |
| F1 | OpenF1 | Free historical API | Personal/research-only hold | Public documentation describes unofficial community access; no commercial rights established. |
| NBA stats | NBA.com / nba_api | Public endpoints/client | Rejected for WolfEdge betting use | NBA terms restrict commercial and gambling use. An open-source client is not a data license. |

The register is a decision record, not a legal opinion. Re-check provider and upstream terms immediately before any real integration; terms, free quotas, and coverage can change.

## Required source contract

Every provider, endpoint, dataset, and sport/competition combination must have a separate acceptance record with these fields:

- `source_id`, provider legal name, endpoint/dataset/release, sport, competition and territory.
- `terms_url`, `license_name`, license/version/date checked, evidence snapshot/hash, review date and reviewer.
- `commercial_allowed`, `betting_allowed`, `public_display_allowed`, `redistribution_allowed`, `derived_data_allowed`, `model_training_allowed`, `historical_storage_allowed`; each is tri-state (`true`, `false`, `unknown`). Unknown must fail closed.
- Upstream rights status separately from provider permission; identify league/team/bookmaker/third-party restrictions.
- Attribution text and placement, share-alike obligations, retention/deletion rules, rate limits, quota, pricing and overage behavior.
- External ID namespace and documented identity semantics; corrections/deletions policy; season and competition coverage.
- Timestamp semantics: event time, source publication/availability time (if provided), retrieval time, timezone, precision, latency and historical revision behavior.
- Data dictionary, completeness expectations, known gaps, status/finality semantics, response schema version and normalizer version.
- Operational owner, credential secret name (never credential value), request budget, kill switch and incident contact.

A source is not accepted if any required legal permission is `unknown`, source identity is ambiguous, timestamp semantics are undocumented for the intended evaluation, or retention/redistribution requirements cannot be met.

## Data ingestion invariants

1. No source response is a canonical entity identity. Resolve provider-scoped external IDs through the existing fail-closed identity layer.
2. Store append-only observations with provider, endpoint, external ID, event time, source-observed/available time when supplied, retrieval time, response hash/evidence reference, adapter version and normalizer version.
3. Never fabricate `known_at`. If historical availability time is absent, that dataset cannot support point-in-time pregame backtests for those observations.
4. Preserve corrections as new observations/events; never overwrite prior evidence or silently repair mixed-version reciprocal pairs.
5. Keep provider-specific observations isolated until exact canonical identity and reciprocal-pair checks pass.
6. Distinguish current odds snapshots from historical odds. Current-only odds cannot be used to reconstruct historical market closing lines.
7. No single community or unofficial feed may be used as sole authority for settlement or financial outcomes.
8. No ingestion/backfill occurs before source acceptance and bounded smoke-test approval.

## Activation stages and the ideal time to add providers

### Gate A — Legal and commercial acceptance
Written permission covers the exact sport/competition, territory, betting use, display, model use, retention and any third-party rights. Public terms alone are insufficient where they leave upstream rights unresolved.

### Gate B — Technical contract
Endpoint/dataset schema, external ID namespace, event-time and availability-time semantics, correction policy, rate limits, quota, and attribution are documented. Adapter contract tests run against fixtures.

### Gate C — Bounded smoke test
Only after Gates A and B: use a dedicated staging credential, strict request cap, one sport/competition, limited date range and no production writes. Record request IDs, quota before/after, retrieval timestamp, response hash and schema validation. Stop on unexpected cost, rights ambiguity, schema drift or quota behavior.

### Gate D — Shadow ingestion and quality
Append-only staging observations; no production model consumption. Measure coverage, missingness, duplicate IDs, identity resolution, correction frequency, timestamp latency, pair integrity and reproducibility across repeated pulls.

### Gate E — Quantitative acceptance
A defensible point-in-time dataset, rolling-origin/out-of-sample evaluation, stable baselines and calibrated outputs are demonstrated. Provider differences are measured on the same eligible game population. No performance or edge claim follows from data availability alone.

**Ideal time to add a provider:** after Gates A and B are complete, as a bounded staging smoke test; connect it to the quantitative pipeline only after Gates C and D pass. Public production display or model use requires the applicable legal gates and product release controls. Do not wait for every sport to be ready: accept each sport/provider independently.

## Recommended order for WolfEdge

1. **Odds reference layer:** The Odds API, one bounded current-odds sport sample, only after the user supplies a key and the exact account/terms are rechecked. The free 500-credit monthly allowance is for sampling, not high-frequency polling or historical odds.
2. **NFL historical research:** nflverse datasets with CC BY 4.0 only, per-release license checks and attribution. Keep CC BY-SA FTN data excluded unless product distribution deliberately satisfies share-alike.
3. **Soccer supplemental fixtures/results:** OpenLigaDB only as a secondary feed, with ODbL obligations and explicit quality labels; compare against the existing Soccer source before adoption.
4. **Basic event/entity discovery:** BALLDONTLIE only for endpoints actually available on the free plan. Do not assume free player/team statistics. NBA underlying rights remain a separate unresolved gate.
5. **NBA historical statistics:** no provider currently clears both commercial/betting rights and defensible point-in-time history at zero cost. Keep canonical shadow code and synthetic tests; do not import unlicensed datasets.
6. **MLB/NHL and other sports:** leave adapters disabled until a source-specific rights and timestamp assessment passes. Cricket/Cricsheet is a future expansion candidate, not a current priority.

## Explicitly not authorized by this change

- No API keys or accounts created, no API calls, no credits spent.
- No provider adapters or scheduled polling enabled.
- No real datasets, imports, migrations, Neon writes or backfills.
- No production model/calibrator/stake activation, deployment or Cloudflare work.
- No claim of predictive improvement, calibration, edge or profitability.

## Next measurable work

After this contract is reviewed, implement a pure provider-source eligibility validator (tri-state rights fail-closed, required metadata and sport/competition scope), unit tests for acceptance/rejection, and a fixture-only source registry. Keep persistence and network adapters separate until the legal and technical gates pass.
