# P0 — Security and data integrity checklist

## Implemented on staging

- [x] WebSocket access uses short-lived, single-use tickets with Origin and account-state checks; no JWT fallback in the socket URL.
- [x] Refresh rotation, logout, and account suspension serialize on the user row; refresh reuse revokes the token family.
- [x] Admin privilege reductions lock the active-admin set and preserve the last active administrator.
- [x] Login rate limiting uses the peer address unless the direct peer belongs to an explicitly configured trusted proxy; forwarded headers are not trusted by default.
- [x] PostgreSQL task/sync locks are atomic and fail closed; historical sync state is row-locked and concurrency-tested.
- [x] Ledger files use atomic replacement; monthly entries validate immutable hashes, unique IDs, dates, numeric ranges, and paper stake=0.
- [x] The ledger preloads every month represented in the slate before indexing fixture IDs. CI validates all monthly files and the quarantine archive.
- [x] The 2027-01 duplicate-registration incident was reconciled: 64 canonical entries remain in the January monthly ledger; 2,663 later pending, zero-stake duplicates are preserved unchanged in docs/data/ledger_quarantine/2027-01-duplicates.json.
- [x] Live and historical soccer ingestion share provider-scoped af-<fixture_id> identity and strict team/fixture validation (migration 0017).
- [x] Prediction persistence validates probabilities, odds, edge, calibration, completeness, outlier state, and the configured edge-to-units schedule before writes.
- [x] Database constraints enforce ModelPrediction probability, odds, side/result, and positive-stake invariants (migration 0018). Migration preflight refuses to rewrite invalid legacy rows.
- [x] Each fixture pipeline run is isolated in a database savepoint; one fixture failure cannot commit its partial writes.
- [x] Push and pull-request CI runs migrations, PostgreSQL concurrency tests, ledger validation, Python tests, and Node atomic-write tests.
- [x] Injury fetch envelopes and observations have append-only ORM storage, strict constraints, idempotent persistence and fresh-transaction retry handling (migration 0020); provider acquisition remains disconnected.
- [x] Player/team identity and player-team affiliation have strict bitemporal offline resolvers, append-only correction/revocation semantics, exact-scope checks and regression tests; canonical player fixture projection, evidence fusion and minutes history remain pure/offline.
- [x] Crosswalk persistence, review and provenance requirements are documented in `docs/player-identity-persistence-design.md`; no crosswalk tables or migration have been created.

## Deployment gates — deliberately not executed

- [ ] Configure TRUSTED_PROXY_IPS with the exact reverse-proxy peer CIDRs used by the production deployment. Leaving it empty is safe but may rate-limit users behind a shared proxy as one address.
- [ ] Run and review migrations 0017/0018/0020 against the target database. Migration 0018 intentionally aborts if legacy prediction rows violate the new invariants; migration 0020 adds append-only injury history. Inspect preflight results rather than bypassing constraints.
- [ ] Verify production secrets, provider credentials, API request budget, and licensing before any historical data acquisition.
- [ ] Keep experimental models in shadow mode. Do not activate calibration or connect experimental engines to stakes without sufficient versioned out-of-sample evidence and a separate manual approval.
- [ ] Merge PR #6 and deploy only after explicit owner approval.

No live provider backfill, paid API call, crosswalk migration, calibration activation, merge, or deployment is part of this staging completion. Crosswalk persistence remains a reviewed design, not an implemented schema.


## Additional crosswalk schema blocker found during P0 review

- The current ORM inventory has no canonical `Player` entity/table. Consequently, `canonical_player_id` has no persisted FK target yet; offline resolver IDs are contract-level identifiers only.
- The current affiliation scope (`canonical_player_id + sport`) cannot distinguish concurrent club, national-team, reserve-team or competition-specific affiliations. A domain scope must be specified before constraints or migration are designed.
- These findings are recorded in section 10 of `docs/player-identity-persistence-design.md`. They are deliberate blockers, not permission to create a player table or crosswalk migration. The next schema-design step requires an explicit canonical-player lifecycle and affiliation-scope decision.


### Follow-up design review — canonical player lifecycle and competition context

- [x] Expanded the proposed canonical Player lifecycle: proposed/active/merged/retired/quarantined states, non-recycled IDs, separately reviewed profile creation and provider crosswalks, append-only merges, and cycle-safe redirect requirements.
- [x] Specified the conceptual Competition and season/edition catalog separately from legacy Match.league strings and provider competition IDs.
- [x] Specified fixture-scoped affiliation resolution inputs and fail-closed outcomes, including source coverage and distinction between contract, registration, roster, lineup and fixture eligibility.
- [x] Added SOC/NBA acceptance scenarios for concurrent club/national-team relations, loans, reserve/development teams, competition editions and post-cutoff knowledge.
- [ ] Domain owner review of lifecycle states, competition hierarchy, relation taxonomy and approval permissions.
- [ ] Verify permitted source evidence, retention, licensing and human-review responsibilities.
- [ ] Only after those decisions and explicit approval: design database constraints, migrations and a read-only persistence adapter. No schema or runtime behavior was changed in this follow-up.


### Follow-up design review — relation taxonomy and review controls

- [x] Documented candidate fact families separately: contractual association, club/national/academy/reserve/development membership, loan relationship, competition-edition registration, fixture selection and lineup.
- [x] Specified that loan parent/host, roster, competition registration, fixture selection and lineup are not interchangeable evidence; fixture eligibility remains an independent conclusion.
- [x] Defined contextual conflict scope and separate evidence/coverage states; absence of a record is not treated as confirmed absence without source coverage.
- [x] Proposed reviewer/approver separation, no self-approval, read-only engine access and dual approval for high-impact merges/corrections.
- [ ] Domain owner approval of taxonomy, cardinality, role assignments and double-approval thresholds.
- [ ] Verify source licensing, permitted evidence fields, retention and deletion requirements.
- [ ] Only after explicit approval: revise resolver contract, design persistence constraints/migrations and implement a read-only adapter. No runtime/schema changes were made.


### Static resolver/reader boundary review

- [x] Reviewed the offline player/team identity and affiliation resolver boundary; documented that approved-row filtering, active canonical-player validation, global event-ID uniqueness, coverage semantics and fixture eligibility belong to the future read-only adapter/domain contract.
- [x] Confirmed no runtime change is currently justified; keep resolver signature and behavior unchanged until the domain contract and source policy are approved.
- [ ] Approve the relation-scoped resolver contract and reader acceptance tests before any persistence implementation.


### Follow-up design review — competition identity

- [x] Separated canonical Competition, CompetitionEdition and optional CompetitionStage.
- [x] Defined distinct provider crosswalk namespaces for Competition and Edition, with temporal/bitemporal history and recycled-ID handling.
- [x] Specified that season/edition is evidence-backed and is not inferred from kickoff year or legacy `Match.league`.
- [x] Defined fixture context, unknown/unresolved edition behavior, and additive migration principles without automatic string backfill.
- [ ] Domain owner approval of competition hierarchy, edition keys, stage granularity and cardinality.
- [ ] Validate source/provider licensing and competition/edition coverage before selecting an ingestion strategy.
- [ ] Approve acceptance tests for SOC and NBA before runtime schema or resolver changes.


### Static ORM review — competition and fixture namespace

- [x] Confirmed no canonical Competition/CompetitionEdition ORM catalog exists in the inspected models.
- [x] Recorded current string-based league/season/competition fields and the Match `(league, ext_id)` uniqueness boundary.
- [x] Recorded Team.api_id provider limitation and the need to keep historical labels/snapshots intact.
- [ ] Define canonical fixture namespace and inspect existing duplicate/collision patterns before changing Match uniqueness.
- [ ] Approve additive FK strategy and staging-only synthetic migration tests; no real-data backfill without separate authorization.
### Follow-up P0 — contrato de identidad canónica de fixtures (30 de diciembre de 2026)

- [x] Separar identidad canónica del evento, IDs externos namespaced y crosswalk bitemporal revisado.
- [x] Definir tratamiento de reprogramaciones, IDs reciclados, cambios de estado, resultados corregidos, alias y fusiones append-only.
- [x] Definir snapshots de atributos y reconstrucción estricta as-of para excluir información conocida después del cutoff.
- [x] Añadir matriz de aceptación SOC/NBA y gates de compatibilidad para Match, FixtureStatsSync, TeamStat y referencias históricas.
- [ ] Documentar y aprobar namespaces/garantías de IDs de cada proveedor y deporte.
- [ ] Inspección read-only autorizada de colisiones y duplicados existentes antes de diseñar cambios de unicidad.
- [ ] Aprobar estados, transiciones, reglas de continuidad/merge y jerarquía Competition/Edition.
- [ ] Diseñar tests PostgreSQL y migración aditiva solo tras aprobación de dominio y esquema.

El contrato está en `docs/fixture-identity-contract.md`. La revisión detectó que `Match(league, ext_id)` no incorpora provider/sport; el fallback de ingesta por equipos y kickoff ±14h no deja crosswalk explícito; y los atributos actuales no conservan un historial completo de calendario/estado. No se modificó runtime, ORM ni schema. No se consultó ninguna base de datos ni proveedor, no se hicieron backfills ni se consumieron créditos.
### Follow-up P0 — auditoría de compatibilidad de identidad de fixtures (30 de diciembre de 2026)

- [x] Inventariadas dependencias de Match.id, provider fixture IDs y numeric fixture_id en cuotas, estadísticas, predicciones, shadow y settlement.
- [x] Documentado que TeamStat usa (team_id, fixture_id) sin provider y FixtureStatsSync usa provider + fixture_id sin sport/product/entity_kind.
- [x] Documentado que NBA observations son append-only/as-of pero todavía no tienen crosswalk hacia Match/canonical fixture.
- [x] Documentado el riesgo de upsert por equipos/kickoff ±14h, snapshots de cuotas reemplazables y settlement basado en el resultado actual de Match.
- [x] Propuesta de compatibilidad aditiva que conserva Match.id y los snapshots históricos; matriz de pruebas sintéticas.
- [ ] Aprobar política de settlement correction y evidencia de resultado usada.
- [ ] Aprobar almacenamiento histórico de cuotas si se requieren backtests de mercado/CLV.
- [ ] Aprobar namespace y claves nuevas para TeamStat/FixtureStatsSync.
- [ ] Inspección read-only autorizada de colisiones antes de cualquier migración.

Detalle: `docs/fixture-identity-compatibility-audit.md`. Solo revisión estática. Sin SQL, DB inspection, runtime/schema changes, migración, proveedor ni backfill.
### Follow-up P0 — plan de preflight read-only de fixtures (30 de diciembre de 2026)

- [x] Preparadas consultas candidatas para duplicados/colisiones de Match, consistencia SOC ext_id/fixture_id, TeamStat y FixtureStatsSync.
- [x] Preparadas comprobaciones de referencias en ShadowPrediction, ModelPrediction, OddsSnap, HistoricalCorrection y NBA observations.
- [x] Definidas reglas de ejecución read-only, clasificación de anomalías y stop gates.
- [ ] Validar consultas contra schema sintético y revisar planes/índices.
- [ ] Obtener autorización explícita antes de inspeccionar cualquier DB real.
- [ ] Revisar resultados con propietario del dominio antes de diseñar constraints/migración.

Detalle en `docs/fixture-migration-preflight-plan.md`. Las consultas son propuestas y no se ejecutaron. Sin conexión a DB, SQL live, cambios de esquema, backfills ni proveedores.
### Follow-up P0 — revisión de precisión del preflight de fixtures (30 de diciembre de 2026)

- [x] Revisar las consultas candidatas contra los campos ORM estáticos.
- [x] Identificar joins TeamStat que necesitaban provider/source y namespace SOC explícitos.
- [x] Corregir conceptualmente comparaciones FixtureStatsSync para detectar discrepancias con NULL.
- [x] Exigir reciprocidad de observaciones NBA, no solo dos IDs de equipo distintos.
- [x] Distinguir OddsSnap actual de una serie histórica de cuotas y documentar el límite de provenance del settlement shadow.
- [ ] Ejecutar tests de consultas contra schema sintético equivalente a migraciones 0017–0020.
- [ ] Revisar planes/índices en entorno sintético representativo.
- [ ] Obtener autorización read-only separada antes de consultar filas reales.
- [ ] Diseñar evidencia/evento correctivo de settlement antes de cualquier re-settlement.

Detalle: `docs/fixture-preflight-query-review.md`. No se ejecutó SQL ni se modificaron modelos, migraciones o datos.
### Follow-up P0 — evidencia de resultados y correcciones de settlement (30 de diciembre de 2026)

- [x] Revisar settlement shadow y sus tests: la primera settlement copia marcador/outcome desde Match y no sobrescribe resultados ya existentes.
- [x] Identificar la falta de referencia explícita a la observación/fuente/versionado de resultado.
- [x] Definir separación conceptual entre Match projection, ResultObservation, SettlementEvent y SettlementRevision.
- [x] Definir políticas original-as-known y latest-approved sin mutación silenciosa.
- [x] Añadir escenarios SOC/NBA, idempotencia, identidad conflictiva y corrección tardía.
- [ ] Aprobar fuentes/precedencia, reglas de resultado por mercado/deporte y retención.
- [ ] Diseñar constraints append-only, concurrency e identidad exacta.
- [ ] Crear pruebas sintéticas y un reader read-only; no re-settlement operativo sin aprobación.

Detalle: `docs/shadow-settlement-evidence-contract.md`. Solo diseño documental; no se modificó settlement worker, ORM, schema ni datos.

### Follow-up P0 — pruebas sintéticas del preflight de fixtures

- [x] Añadido `backend/tests/test_fixture_preflight_queries.py` con schema SQLite en memoria.
- [x] Cubiertas reglas de namespace TeamStat, discrepancias NULL-safe FixtureStatsSync, reciprocidad NBA y preservación del resultado shadow frente a corrección posterior de Match.
- [ ] Confirmar ejecución satisfactoria en CI sobre el commit de tests.
- [ ] Revisar SQL/planes e índices en PostgreSQL sintético antes de cualquier preflight real.

No se conectó ninguna DB real ni se ejecutó SQL contra datos compartidos. El test no llama proveedores ni altera runtime/schema.

- [x] Ampliadas las pruebas NBA para detectar snapshots con una o tres observaciones y duplicados del mismo equipo incluso cuando el total de filas es dos.
- [ ] Ejecutar y confirmar las seis pruebas en CI; no inferir éxito de la mera presencia del test.

### Follow-up P0 — diagnóstico CI y expectativa de namespace

- [x] Revisado el log completo de CI #1155: 792 passed, 1 failed.
- [x] Identificado falso positivo en la expectativa de `FixtureStatsSync` para un proveedor distinto de API-Football.
- [x] Corregida la expectativa sin modificar la consulta ni el runtime.
- [ ] Verificar CI sobre el commit correctivo y sobre el HEAD actual.

La corrección solo modifica el test sintético. No se ha alterado el comportamiento productivo ni se ha consultado una base de datos real.

### Follow-up P0 — regresiones del settlement shadow actual

- [x] Añadida suite sintética `backend/tests/test_shadow_settlement_worker.py`.
- [x] Cubiertos settlement inicial, idempotencia, no-overwrite tras corrección posterior de Match, estados no finales, kickoff futuro y cutoff timezone-aware.
- [ ] Confirmar CI de la suite nueva sobre el HEAD vigente.
- [ ] Diseñar y aprobar persistencia de observaciones de resultado, settlement events y revisiones append-only con provenance.

Las pruebas verifican guardrails existentes en SQLite en memoria; no demuestran provenance completa ni habilitan re-settlement. Sin cambios de runtime, ORM o migración.
### Follow-up — duplicate fixture sync evidence (31 Dec 2026)

- [x] Tightened `build_soccer_coverage_evidence`: no sync row or missing canonical crosswalk remains `unknown`; more than one sync row for the same fixture is now `failed` under the API-Football-only evidence contract.
- [x] Added a regression test proving duplicate sync rows fail closed in both affected team-history and league-baseline domains.
- [ ] Confirm CI on the resulting code/test HEAD before treating this guard as validated.
- [ ] Before any DB reader is wired, enforce the same provider/entity namespace in its query and return a consistent read-only snapshot; this pure builder cannot determine whether duplicate rows are legitimate across different providers.

No ORM/schema, migration, provider call, backfill, DB reader, scheduler, endpoint, UI or live-model wiring was changed.
### CI follow-up — duplicate coverage and SQLite timestamp assertions (31 Dec 2026)

- [x] Inspected full Backend P0 tests workflow #1160 (`52982899565`): migrations and ledger validation passed; test step reported 797 passed and 2 failed.
- [x] Diagnosed settlement test failure as SQLite returning a timezone-naive `settled_at` value after round-trip; changed the assertion to normalize via the test's `_utc` helper. No production timestamp behavior was changed.
- [x] Diagnosed duplicate-sync test expectation as over-broad: fixture 1 is referenced by the home-team history domain, not the league-baseline domain. Updated the test to assert only affected domains fail and added a separate duplicate for league fixture 5.
- [ ] Confirm the corrected test suite on the new code/test HEAD before marking this follow-up validated.
- [ ] Keep the duplicate-sync production guard scoped to the provider snapshot/namespace supplied by its future reader; a cross-provider row must not be treated as a duplicate without namespace evidence.

Workflow #1160: 797 passed, 2 failed, 1 warning, 7 subtests passed. PostgreSQL migrations and ledger validation completed. No runtime, ORM, schema, migration, provider, backfill, deployment or live-model changes were made in this follow-up.

### CI follow-up — settlement guardrail expansion (31 Dec 2026)

- [x] Corrected the SQLite score-type test to reflect persistence semantics: Python booleans bound to integer columns round-trip as integers; the test now verifies the stored integer representation rather than expecting the worker to recover the original Python type.
- [x] Added settlement guardrail coverage for invalid batch limits, cutoff boundary behavior, invalid persisted score values, market/sport scope, and SOC prediction-to-fixture sport mismatch.
- [x] Workflow #1164 (run `52984160601`) completed successfully on parent test commit `82e9f854852af0eefeacd2b50a50ec02f1337928`.
- [x] Workflow #1165 (run `52984194645`) completed successfully on current code/test HEAD `1173d0f239515ed2831235c5cb2326eb0d6a4c4c`: **816 passed, 1 warning, 7 subtests passed**. PostgreSQL initialization, migrations, ledger validation and backend/ledger tests including PostgreSQL concurrency all passed.
- [ ] Settlement provenance remains a separate design/schema gate: persist immutable result observations with provider/source identity and payload provenance, append-only settlement events/revisions, and define conflict, precedence, correction and reviewer policies before any operational re-settlement.
- [ ] The latest passing workflow validates this code/test HEAD; it does not resolve the broader PR mergeability/history integration blocker or authorize merge/deployment.

No production settlement behavior, ORM/schema, migrations, provider calls, backfills, deployment or live-model wiring were changed in this follow-up.


### P1 follow-up — límites de evaluación shadow SOC/NBA (31 Dec 2026)

- [x] Revisados estáticamente SOC xG walk-forward y su carga as-of de TeamStat; NBA efficiency walk-forward y observaciones versionadas; evaluación SOC shadow 1X2; y candidatos de calibración separados por deporte.
- [x] Documentado qué mide cada ruta y qué no: SOC 1X2 Brier/Log Loss descriptivos; NBA MAE/RMSE de puntos sin localía ni probabilidad de ganador; candidatos Platt inactivos y sujetos a 300 OOS + mejora simultánea Brier/Log Loss.
- [x] Registrado el límite común de labels: settlement SOC copia Match actual; NBA usa la última versión observada disponible. Ninguno ofrece todavía una vista de resultado original-as-known con ledger de evidencia completo.
- [x] Confirmado que esta revisión no generó métricas OOS ni ejecutó evaluadores/calibración con datos reales.
- [ ] Cerrar contrato de evidencia de resultado y política de correcciones antes de conclusiones OOS definitivas.
- [ ] Definir protocolo de rolling-origin/folds, cobertura por competición/temporada, incertidumbre y baselines antes de revisar holdouts.
- [ ] Mantener NBA en evaluación de puntos hasta resolver venue/mapping y validar un modelo de probabilidades de resultado.

Detalle: `docs/p1-shadow-evaluation-boundaries.md`. Revisión estática solamente; sin DB real, proveedor, backfill, créditos, runtime/schema/migration, activación ni deployment.


### P1 follow-up — protocolo rolling-origin OOS (31 Dec 2026)

- [x] Definida propuesta temporal expanding-window con folds cronológicos, embargo justificado y holdout final bloqueado.
- [x] Separadas métricas SOC 1X2 y NBA puntos; prohibido inferir ganador/spread/total NBA sin venue validado.
- [x] Añadidos requisitos de label provenance, original-as-known/latest-approved, cobertura/abstención, baselines, incertidumbre y reporte reproducible.
- [ ] Aprobar protocolo, fuentes/licencias, folds, embargo, mínimos por subgrupo y criterios de cobertura antes de ejecutar evaluaciones OOS definitivas.
- [ ] Validar prevención de leakage con pruebas sintéticas antes de usar datos reales.

Detalle: `docs/p1-rolling-origin-evaluation-protocol.md`. Propuesta documental; no se ejecutaron evaluadores, consultas DB, proveedores ni backfills. No se modificó runtime, schema, migraciones, calibración, stakes o deployment.


### P0 security posture — branch protection observation (31 Dec 2026)

- [x] Refreshed GitHub branch metadata for `staging/p0-security`: GitHub reports `protected=false` and `protection.enabled=false` at this check.
- [ ] Configure a branch ruleset/protection requiring CI and preventing force-push/deletion, after explicit owner approval and a review of the required checks.
- [ ] Verify protection via GitHub API after configuration; do not infer it from repository visibility or PR status.

This is a repository settings observation, not a code defect. No repository settings were changed. The current branch remains staging-only; PR #6 is still draft/open/unmerged.


### CI follow-up — PostgreSQL settlement lock and JSON null filter (31 Dec 2026)

- [x] Workflow #1167 (run `52984976975`) completed successfully on code/test SHA `07ba81225abed72a922f3675474faeb821632be7`.
- [x] Full backend/engine/API suite: **817 passed, 1 warning, 7 subtests passed**.
- [x] PostgreSQL 16 container initialization, Alembic migrations and ledger validation passed.
- [x] PostgreSQL settlement integration test confirmed a locked prediction is skipped by the worker and can be settled after lock release.
- [x] Replaced unsupported PostgreSQL JSON equality comparison with a JSON-text null check while retaining SQL NULL handling.
- [ ] Re-run CI if subsequent code changes touch runtime/tests. The later commits `546df75`, `3f124d8` and `d945230` are documentation-only and do not alter the tested code.

### Repository governance — branch protection snapshot (31 Dec 2026)

- [x] GitHub branch API reports both `staging/p0-security` and `main` as `protected=false` at the time checked.
- [ ] Review and enable suitable rulesets for both branches with required checks, no force-push and no deletion, subject to owner approval.
- [ ] Verify the resulting settings from GitHub after any approved change.

No branch settings were changed. The fact that `main` is unprotected is recorded as a governance risk only; this work did not push to or modify `main`.


### P1 NBA — identidad de fixture y evidencia de venue (31 Dec 2026)

- [x] Confirmado en ORM que `Match.fixture_id` es legacy API-Football y no debe reutilizarse como NBA provider game ID.
- [x] Confirmado que `NBATeamGameObservation` no almacena home/away, venue ni neutral-site evidence; el walk-forward actual usa orden determinista arbitrario y ajuste de localía neutral.
- [x] Diseñado namespace completo provider/product/sport/entity_kind/external_id, crosswalk append-only, cobertura explícita y abstención ante mapping ambiguo.
- [x] Separado contrato de venue/home-away/neutral de la identidad del fixture; prohibido inferirlo por orden de IDs, nombres o arena habitual.
- [ ] Aprobar proveedor/producto, crosswalk, revisión/revocación, venue evidence, licencia y retención antes de implementar.
- [ ] Implementar y probar reader read-only con fixtures sintéticos antes de cualquier collector o backfill.

Detalle: `docs/nba-fixture-mapping-and-venue-contract.md`. Diseño documental; sin ORM/schema/migration/runtime/provider/backfill/scheduler/model/stake/deployment changes.


### Roadmap multideporte — reintegración (31 Dec 2026)

- [x] Auditado estáticamente el inventario: el núcleo histórico declara NFL, NBA, MLB, SOC y NHL; el registry shadow moderno solo implementa SOC y NBA.
- [x] Confirmado que NFL y NHL tienen gates contextuales legacy para QB/goalie titular; no son evidencia de evaluación OOS.
- [x] Documentada una ruta de reintegración modular para NFL, MLB y NHL sin trasladar coeficientes/calibración entre deportes.
- [ ] Aprobar orden y criterios de reintegración cuando los gates SOC/NBA lo permitan.
- [ ] Para cada deporte, completar identidad, fuentes/licencia/cobertura, contratos as-of, labels, motor específico, tests y evaluación rolling-origin antes de shadow collection.

Detalle: `docs/multisport-reintegration-readiness.md`. Auditoría estática; sin runtime, modelos, proveedores, créditos, backfills, schema, UI o deployment changes.


### P1 SOC/NBA — auditoría de gates de implementación (31 Dec 2026)

- [x] Inspeccionados SOC walk-forward, SOC shadow evaluator, SOC shadow generator y tests; confirmados guards de identidad y features pre-kickoff.
- [x] Inspeccionados NBA walk-forward, efficiency readers, as-of reader y tests; confirmada selección de última versión conocida antes del cutoff para features.
- [x] Registrado que SOC labels siguen procediendo de Match actual y NBA targets de la última observación almacenada; falta lineage completo de ResultObservation/SettlementEvent/Revision.
- [x] Registrado que ambos walk-forward aceptan datetime naive como UTC, mientras el NBA history reader exige timezone-aware; contrato público pendiente de unificación.
- [x] Separados gaps SOC (rolling-origin, universo elegible/cobertura y baseline) y NBA (crosswalk fixture, venue, label policy, folds y baseline).
- [x] Definida secuencia de pruebas sintéticas de corrección tardía, conflictos de fuente, identidad revocada y leakage deliberado.
- [ ] Aprobar política de labels/fuentes y contrato de evidencia SOC/NBA antes de reader/writer o migración.
- [ ] Unificar y probar el contrato de timestamps públicos sin romper normalización de timestamps recuperados desde SQLite.
- [ ] Implementar tests sintéticos y reader read-only; solo después conectar los evaluadores rolling-origin.
- [ ] Cualquier cambio runtime/tests debe quedar validado por CI sobre su SHA exacto.

Detalle: `docs/p1-soccer-nba-next-implementation-gates.md`. Auditoría estática; no se ejecutaron evaluadores, DB, proveedores, backfills ni migraciones. Sin schema/runtime/stakes/model activation/deployment/merge/main changes.


### P1 SOC/NBA — matriz de pruebas sintéticas de evidencia (31 Dec 2026)

- [x] Convertidos los gaps de labels/evidencia en una matriz de escenarios SOC y NBA sin proveedores ni datos reales: finality, resultados incompletos, correcciones tardías, conflictos, identidad revocada y retries.
- [x] Separadas correcciones de box score NBA de correcciones de resultado; el venue permanece evidencia independiente y no inferible por orden de equipos.
- [x] Definidos invariantes original-as-known/latest-approved y pruebas de leakage para lectores as-of.
- [x] Definida matriz de equivalencia SQLite/PostgreSQL para timestamps, JSON null, idempotencia, locks y namespace uniqueness.
- [ ] Aprobar reglas de mercado SOC 1X2 (regulación/ET/penaltis/awarded) y NBA (final/overtime/box score vs resultado).
- [ ] Aprobar proveedores, namespaces, published_at/captured_at, licencia/retención y precedencia/conflict resolution.
- [ ] Implementar tests sintéticos con TDD y reader read-only únicamente después de cerrar esas decisiones.
- [ ] No implementar writer/migración hasta aprobar dominio, tests, constraints y rollback.

Detalle: `docs/p1-soccer-nba-result-evidence-test-matrix.md`. Solo especificación documental; sin runtime/schema/migraciones, consultas DB, proveedor, backfill, gasto, modelo live ni deployment.

## 31 Dec 2026 — SOC/NBA result-evidence lifecycle proposal

- Added `docs/p1-soccer-nba-result-evidence-lifecycle-proposal.md` as a design proposal only.
- Separates immutable provider observations, versioned result resolutions, first settlement events, and append-only settlement revisions.
- Defines `original-as-known`, `latest-approved`, and current operational projections as distinct views; no report should silently mix them.
- Requires separate published/captured/effective/known/approved timestamps, full provider namespace and payload hash, conflict abstention, reviewer separation, explicit reversals, and sport/market-specific result semantics.
- Keeps SOC 1X2 regulation/extra-time/penalty/awarded rules and NBA final/overtime/box-score/venue rules open for domain approval; no provider precedence is assumed.
- No ORM, schema, migration, runtime reader/writer, endpoint, scheduler, provider call, backfill, real data, live model, stake, deployment, merge, or main-branch change.
- Next gate: review and approve the domain decisions before designing a read-only evidence reader and implementing synthetic tests. Any implementation remains on `staging/p0-security` and must pass CI on its exact code SHA.

## 31 Dec 2026 — SOC/NBA temporal label audit

- Added `docs/p1-soccer-nba-temporal-label-audit.md` after static review of SOC walk-forward, SOC shadow evaluation, NBA walk-forward and their existing tests.
- SOC walk-forward currently uses mutable `Match.home_score/away_score` labels; NBA walk-forward selects the latest currently stored observation per provider game/team before applying the target window. Neither provides historical label reconstruction by `known_at`.
- SOC shadow evaluation checks forecast timestamp ordering but does not validate evidence provenance/finality/market semantics of the outcome label.
- Evaluator naive-datetime normalization differs from strict timezone-aware reader/ingestion contracts; define one boundary contract and isolate SQLite normalization in persistence adapters.
- NBA deterministic team ordering is not venue evidence; point MAE/RMSE must not be presented as home/away winner or market evaluation.
- Existing feature availability controls remain useful; these findings do not invalidate them, but label lineage is a separate unresolved gate.
- Next: approve market-specific label semantics and as-of views, then design read-only evidence query and synthetic tests. No runtime changes, migration, provider calls, backfill, live model or deployment.

- Follow-up review of `soccer_xg_data.py` and `nba_efficiency_data.py` confirmed that both feature readers enforce pre-cutoff availability (SOC via `TeamStat.updated_at`; NBA via latest version with `observed_at < cutoff`). The unresolved asymmetry is primarily target-label lineage: mutable/current result labels versus historical as-of features. Details and correction are in `docs/p1-soccer-nba-temporal-label-audit.md`.

### P1 follow-up — matriz de política de resultados SOC/NBA (31 Dec 2026)

- [x] Añadida `docs/p1-soccer-nba-result-policy-decision-matrix.md` para separar observaciones, resolución, primer settlement y revisiones append-only.
- [x] Comparadas tres alternativas: continuar usando Match mutable, tomar siempre la última observación o separar evidencia/resolución/settlement/revisión; se recomienda la tercera.
- [x] Definidos los tiempos provider_published_at, captured_at, event_effective_at, known_at y approved_at sin sustituir timestamps ausentes.
- [x] Documentados casos SOC (reglamentario, prórroga, penaltis, abandoned, awarded, corrección y conflicto) y NBA (overtime, box score, resultado, identidad, venue y conflicto).
- [x] Mapeadas las pruebas existentes verificadas y los casos aún no cubiertos; no se atribuye cobertura a pruebas no inspeccionadas.
- [ ] Aprobar la semántica exacta de settlement SOC 1X2 y NBA final/overtime por mercado.
- [ ] Aprobar fuentes/feed, namespace, licencia, retención, precedencia y workflow de revisión.
- [ ] Diseñar y probar un reader read-only con abstención antes de writer o migración.
- [ ] Mantener CI asociada al SHA exacto de cualquier cambio de código/tests; este follow-up es documental.

No se añadió ORM, schema, migración, runtime, reader/writer, endpoint, scheduler ni proveedor; no hubo backfill, consulta a DB real, gasto, activación, stake, merge o deployment.

### P1 follow-up — pure result evidence contract (31 Dec 2026)

- [x] Added `backend/app/engine/result_evidence.py`: immutable `ResultObservation` and `ResultResolution` dataclasses plus a pure read-only resolver for SOC/NBA.
- [x] Enforced complete provider/feed/entity namespace, SHA-256 payload hash, aware timestamps and immutable normalized result fields.
- [x] Enforced strict `captured_at < known_at`; observations exactly at cutoff are excluded.
- [x] Selected latest captured version per namespace before checking final status, so a later suspended/non-final correction cannot revive an older final observation.
- [x] Exact retries are deduplicated; same namespace/version with conflicting payload or normalized metadata fails closed.
- [x] Provider agreement resolves with full lineage; provider disagreement returns conflict; no source precedence is applied.
- [x] Added `backend/tests/test_result_evidence_contract.py`; focused local run passed 14 tests.
- [x] Workflow #1171 (run `52990020116`) passed on code/test SHA `94c670e8d49d8f93877259aa672c5f97f826fd88`: 831 passed, 1 warning, 7 subtests passed. PostgreSQL initialization, migrations, ledger validation and full backend suite passed.
- [ ] Build and review the database-backed read-only reader with approved canonical crosswalks and explicit coverage states.
- [ ] Approve sport/market result semantics, source licensing, provider precedence/conflict workflow and retention before persistence/writer/migration.

This is a pure in-memory contract only. It does not read/write the database, call providers, resolve crosswalks, settle a market, run a backfill, activate models, or change live stakes. The CI result validates the code/test SHA above, not later documentation-only commits.

### P1 follow-up — investigación de contratos públicos SOC/NBA (31 Dec 2026)

- [x] Revisada la documentación pública de API-Football v3: fixture identity, estado, score de halftime/fulltime/extratime/penalties.
- [x] Revisada la documentación pública de API-Sports NBA v2 y Basketball v1: game identity, status, period/quarter linescores, overtime y total.
- [x] Registrada la cuota publicada del plan gratuito de Basketball (100 requests/día) y que las cuotas se consultan por producto.
- [x] Documentados los gaps de publicación/captura, historial de correcciones, versionado, licencia y retención.
- [ ] Verificar términos/licencia y retención para el uso concreto de WolfEdge antes de almacenar o redistribuir datos.
- [ ] Diseñar fixtures sintéticos de normalización por periodo/estado, sin payloads reales.
- [ ] No llamar endpoints ni consumir cuota deportiva hasta que se apruebe el presupuesto/credenciales y el test controlado.

Ver `docs/p1-soccer-nba-provider-result-contract-research.md`. La investigación es documental; no se hizo ninguna llamada a API-Football/API-Sports ni se descargó dato deportivo.

### Webflow — WolfEdge read-only site audit (31 Dec 2026)

- [x] Located the connected Webflow site “WolfEdge” and inspected its saved site metadata and five pages.
- [x] Ran saved-page SEO audit: 7 findings (Style guide missing title/description; missing JSON-LD on all five pages).
- [x] Ran Home accessibility audit: 14 duplicate-ID findings in repeated component paths; component-level investigation required before changing any IDs.
- [x] Ran site asset alt-text audit: 39/39 assets flagged missing alt text.
- [x] Ran invalid CSS audit: zero findings.
- [x] Ran saved-site script diagnostics: zero findings; this is not a load-time/Core Web Vitals/Lighthouse measurement.
- [x] Inspected Home, Methodology, About and Legal Disclaimer component trees; documented placeholder fixtures/odds/analyst names, unverified prices/testimonial and incomplete legal page structure.
- [x] Documented recommendation to keep Webflow as marketing/docs CMS and the custom WolfEdge app/backend as source of truth for data, models, settlement and authenticated product functions.
- [ ] Reconcile demo placeholders and product claims against approved actual functionality before public release.
- [ ] Complete and review the Legal Disclaimer before public publication.
- [ ] Resolve duplicate IDs after component-level inspection; classify assets and add accurate alt text or mark decorative.
- [ ] Decide Style guide indexing; add accurate page-specific structured data only where appropriate.
- [ ] Inspect published pages/assets/fonts and run real performance measurements after an actual preview/live URL is available.

Details: `docs/webflow-wolfedge-site-audit.md`. Read-only audit only. No Webflow content/settings/assets/domain/analytics/publish changes; no GitHub main/merge/deploy or model/provider changes.


### P1 follow-up — auditoría matemática y coherencia de fórmula SOC/NBA (31 Dec 2026)

- [x] Inspeccionada la fórmula de página estática `docs/top5.js`, el motor versionado `walters_core.py`, el motor legacy `walters.py`, calibración y selectores Top 5.
- [x] Documentadas divergencias: mezcla modelo/mercado 15–20 % en frontend estático vs probabilidad logística+Platt en backend; CDF normal en motor legacy; pesos de confianza distintos en frontend/backend.
- [x] Confirmado que la ruta estática usa precio 1.91 estimado para hándicap cuando no tiene precio real; no tratar su EV como edge real.
- [x] Añadida auditoría de supuestos de coeficientes, confianza, Poisson, liquidación de totales, calibración y límites de evidencia en `docs/p1-soccer-nba-formula-audit.md`.
- [x] Corregido `ratings_asof`: agregaba todos los partidos de una semana en un diccionario que sobrescribía estimaciones previas por equipo. Ahora promedia las estimaciones de todos los partidos de la semana antes del blend.
- [x] Corregida matriz Poisson: el rango por defecto se amplía hasta que la cola omitida sea inferior a 1e-12; resultado local/empate/visitante se calcula explícitamente para preservar simetría.
- [x] Añadidas pruebas sintéticas de agregación de ratings NBA dentro de la misma semana y simetría/masa de probabilidades Poisson.
- [ ] Confirmar CI de los commits de código más recientes (#1174–#1177) antes de considerar las correcciones validadas.
- [ ] Unificar motor de cálculo y contrato de salida frontend/backend; retirar edge operativo basado en cuotas estimadas.
- [ ] Definir win/push/loss para líneas enteras y asiáticas de cuarto antes de ampliar mercados de totales.
- [ ] Validar coeficientes y ajustes contextuales mediante ablación/rolling-origin OOS con labels versionados as-of; no inferir ventaja o rentabilidad.

La nota 4/10 del informe es una valoración de madurez técnica y coherencia auditable, no una tasa de acierto ni un resultado financiero. No se ejecutó backtest con datos reales, no se descargaron históricos ni se llamaron proveedores deportivos; no se consumieron créditos, activaron calibraciones, modificaron stakes live, desplegó ni mergeó.


### P2 follow-up — preparación de observabilidad shadow SOC/NBA (31 Dec 2026)

- [x] Revisado el collector SOC stake-free, el registry de motores, ShadowPrediction y el sobre walk-forward.
- [x] Confirmado que la colección automática revisada cubre SOC; NBA permanece bloqueado hasta resolver mapping verificable de Match a provider game.
- [x] Separadas las capas necesarias: salud/cobertura de ingesta, drift de features, drift de predicciones, calibración/performance, evidencia de resultados y mercado.
- [x] Definidos denominadores de cobertura y causas de exclusión para no confundir abstención con fallo de datos.
- [x] Propuesta de run report inmutable, incertidumbre/baselines por deporte y alertas no destructivas.
- [ ] Revisar el contrato de run report y sus estados antes de decidir persistencia.
- [ ] Implementar pruebas sintéticas de cobertura, exclusiones, reintentos y métricas insuficientes.
- [ ] Conectar métricas de performance solo a labels evidence-backed as-of y baselines aprobados.
- [ ] No habilitar NBA collector ni acciones automáticas de modelo/stake hasta cerrar sus gates.

Detalle: `docs/p2-shadow-observability-readiness.md`. Auditoría estática y propuesta documental; sin collector/evaluator run, DB real, provider, backfill, schema, endpoint, scheduler, alert, calibration, stake, UI, deployment o merge.


### CI follow-up — fórmula, ratings y distribución Poisson (31 Dec 2026)

- [x] Workflow #1178 (run `52994597835`) pasó sobre test SHA `9567aae78f2ead317794e05f42025fd01cc09fe0`.
- [x] Workflow #1179 (run `52994603738`) pasó sobre code/test SHA `cf76991b2e807d63a856986fdc4fef1e7773d0f1`: **834 passed, 1 warning, 7 subtests passed**. PostgreSQL initialization, migrations, ledger validation y suite backend/ledger completadas.
- [x] Verificado que las dos regresiones nuevas están realmente dentro de las suites ejecutadas; no quedaron anidadas bajo `if __name__ == "__main__"`.
- [x] La corrección Poisson quedó cubierta por el test de simetría, conservación de masa y normalización.
- [x] La agregación semanal de `ratings_asof` quedó cubierta por test sintético.
- [ ] Aclaración de integración: el helper `walters_core.ratings_asof` no es actualmente el productor de `RatingRec`; `backend/app/pipeline.py::recompute_ratings` usa `WaltersEngine.power_ratings`. La corrección del helper no cambia todavía la ruta operativa de ratings.
- [ ] Unificar y validar el contrato de generación de ratings SOC/NBA antes de cambiar la fuente operativa.
- [ ] Repetir CI si se modifica código/test después del SHA `cf76991b2e807d63a856986fdc4fef1e7773d0f1` (los commits posteriores de auditoría/checklist son documentación).

CI #1179 valida el SHA de código/tests indicado, no los commits documentales posteriores. No se ejecutaron backtests reales ni se activaron modelos o calibraciones.
