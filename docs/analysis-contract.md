# WolfEdge — contrato común de análisis y abstención

**Fecha:** 30 de diciembre de 2026  
**Rama objetivo:** `staging/p0-security`  
**Estado:** contrato de producto/API en diseño; no conectado a rutas live ni a UI.  
**Objetivo:** definir una representación común para la ficha de partido sin confundir predicciones operativas heredadas, estimaciones shadow, cuotas observadas y resultados OOS.

## 1. Decisión arquitectónica

El contrato común es una **proyección de lectura**, no una nueva fuente de verdad ni una tabla que sustituya a los registros actuales.

Los motores de cada deporte conservan sus distribuciones, unidades, features y validaciones propias. Un adaptador convierte sus resultados en un documento de análisis que la UI puede representar de forma uniforme. La capa común no recalcula probabilidades, edge, cuotas ni confianza.

La primera implementación debe ser read-only y comenzar con SOC. No debe:
- escribir en `Prediction` ni en `ModelPrediction`;
- convertir `ShadowPrediction` en una selección operativa;
- calcular stakes, unidades o recomendaciones de apuesta;
- completar datos ausentes con defaults numéricos;
- inferir calibración, cobertura completa o rendimiento OOS;
- llamar proveedores ni consumir presupuesto.

## 2. Diferencias actuales que el contrato debe preservar

### `Prediction` y Top 5 heredado

El endpoint `/api/top5` lee `Prediction`, `OddsSnap`, ratings, snapshots de lesiones, clima y estadísticas. `build_candidates()` construye candidatos y `Top5Selector` vuelve a calcular confianza, filtros, ranking y unidades. Esta ruta es una lógica heredada distinta de los motores shadow.

Por tanto, un objeto derivado de `Prediction` debe identificarse como `legacy_operational` y no puede etiquetarse automáticamente como modelo calibrado, análisis validado ni salida del motor SOC/NBA. La presencia de `prob_model`, `prob_market` o `edge_pct` por sí sola no prueba calibración ni procedencia suficiente.

### `ShadowPrediction`

El registro shadow conserva `prediction`, `feature_snapshot`, `source_snapshot`, `feature_cutoff`, `predicted_at`, `engine_version` y, opcionalmente, `market_snapshot`. Es inmutable por partido/mercado/versión.

Para SOC, la proyección shadow actual contiene probabilidades 1X2 y otras magnitudes de goles. Puede alimentar una vista de análisis experimental, claramente marcada como tal, siempre que se validen identidad, timestamps y provenance. No es una predicción calibrada por el simple hecho de existir.

La evaluación NBA actual informa MAE/RMSE de puntos y no dispone de una distribución de ganador/total equivalente. El contrato debe permitir estimaciones de puntos sin fabricar probabilidades NBA.

## 3. Envelope de análisis — versión 1

Cada documento representa un partido y una evaluación concreta del motor. Campos requeridos salvo indicación contraria:

| Campo | Tipo | Semántica |
|---|---|---|
| `contract_version` | string | Versión del contrato, inicialmente `analysis.v1`. |
| `analysis_id` | string | Identificador estable de esta representación. |
| `match` | object | Identidad canónica del partido. |
| `sport` | enum | `SOC` o `NBA` en la primera fase. |
| `competition` | string/null | Competición canónica; null si no está resuelta. |
| `home_team`, `away_team` | object | ID canónico y nombre de presentación. |
| `kickoff_at` | datetime/null | Timestamp ISO-8601 con zona; no asumir zona si falta. |
| `analysis_status` | enum | Estado de disponibilidad descrito en sección 4. |
| `decision` | object | Estado, códigos y explicación de publicación/abstención. |
| `model` | object | Familia, versión, estado de calibración y alcance. |
| `temporal` | object | Cutoff, hora de cálculo y regla temporal. |
| `coverage` | object | Cobertura y lagunas por dominio/fuente. |
| `estimates` | array | Estimaciones producidas por el motor, no recalculadas por UI. |
| `context` | array | Factores cualitativos/cuantitativos con provenance. |
| `market` | object | Mercado observado o explícitamente ausente. |
| `uncertainty` | object | Incertidumbre disponible y limitaciones. |
| `evaluation` | object | Evidencia OOS comparable o estado no evaluable. |
| `generated_at` | datetime | Momento de construir el envelope. |

### Identidad del partido

`match` contiene `canonical_match_id`, `provider_ids[]` y `identity_status` (`verified`, `partial`, `conflict`, `unresolved`). Un nombre parecido, fecha coincidente o cruce de equipos no sustituye una correspondencia de IDs verificada.

### Modelo

`model` contiene:
- `engine_family` y `engine_version`;
- `execution_mode`: `shadow`, `operational_legacy`, `research`;
- `calibration_status`: `validated`, `uncalibrated`, `not_applicable`, `unknown`;
- `calibration_version` y `calibration_scope` (nullable);
- `domain_status`: `in_domain`, `out_of_domain`, `unknown`.

No convertir `calibrated=true` en `validated` sin una referencia a la versión, deporte, mercado y evaluación que lo respalde.

### Temporalidad

`temporal` contiene `feature_cutoff`, `predicted_at`, `kickoff_at`, `availability_policy` y `temporal_integrity`. Para análisis prepartido se exige:
- `feature_cutoff < kickoff_at`;
- `predicted_at < kickoff_at`;
- cada feature usada debe cumplir la política de disponibilidad declarada;
- datos sin timestamp de disponibilidad verificable no se presentan como conocidos antes del partido.

`observed_at`, `published_at`, `valid_from` y `valid_until` son semánticas distintas. No derivar una de otra ni sustituirlas por la fecha de consulta.

## 4. Estados de análisis y abstención

`analysis_status` acepta exactamente:

- `available`: identidad, temporalidad y datos mínimos verificados; se pueden mostrar las estimaciones existentes.
- `provisional`: hay estimación, pero una limitación identificada puede cambiar materialmente el análisis.
- `no_market_signal`: existe estimación, pero no hay mercado comparable/fresco o no se ha demostrado diferencia frente a él.
- `abstained`: conflicto de identidad, insuficiencia, stale, fuera de dominio o incertidumbre no aceptable.
- `not_evaluable`: falta outcome, mercado comparable o cobertura para evaluar rendimiento.

`decision` contiene `status`, `reason_codes[]`, `summary`, `missing_requirements[]` y `recheck_after` (nullable). Códigos iniciales recomendados: `identity_unverified`, `coverage_insufficient`, `source_stale`, `temporal_integrity_failed`, `provider_conflict`, `model_uncalibrated`, `out_of_domain`, `uncertainty_high`, `market_missing`, `market_stale`, `outcome_missing`, `oos_insufficient`.

La abstención no borra las estimaciones internas ni el registro original; controla qué se presenta como conclusión. No debe existir fallback que transforme una abstención en un pick.

## 5. Estimaciones

Cada elemento de `estimates[]` describe una magnitud que realmente produce el motor:

- `market_key`: mercado o variable semántica (`1x2`, `goals_total`, `points_margin`, etc.);
- `measure`: `probability`, `expected_value`, `distribution`, `mean`, `interval`;
- `outcomes[]`: etiqueta, valor y unidad cuando proceda;
- `distribution`: opcional, con familia y parámetros documentados;
- `unit`: `probability`, `goals`, `points` u otra unidad explícita;
- `calibration_status`;
- `source_engine_version`.

Reglas:
- Las probabilidades deben ser finitas, estar entre 0 y 1 y sumar 1 dentro de una tolerancia documentada cuando sean un conjunto exhaustivo (por ejemplo 1X2).
- No presentar una probabilidad si el motor solo produce una media o error de puntos.
- No derivar probabilidades de ganador desde MAE/RMSE.
- No mostrar un intervalo si no fue calculado por el motor/método correspondiente.
- No redondear antes de validar; el redondeo es solo de presentación.
- Una distribución o probabilidad shadow debe llevar su estado experimental visible.

## 6. Cobertura y provenance

`coverage` contiene `overall_status` (`complete`, `partial`, `unknown`, `failed`) y `domains[]`. Cada dominio especifica `name`, `status`, `required`, `records_expected` (nullable), `records_received` (nullable), `as_of`, `reason` y `source_ids[]`.

`context[]` representa una señal explicativa. Campos:
- `factor_key`, `label`, `value`, `unit`;
- `direction`: `positive`, `negative`, `neutral`, `unknown`;
- `evidence_status`: `verified`, `partial`, `unverified`, `conflicting`;
- `predictive_status`: `validated_feature`, `descriptive_only`, `pending_validation`;
- `source_refs[]`, `observed_at`, `published_at`, `valid_until`;
- `used_by_model`: boolean y `effect_method` nullable.

Una señal no puede afirmar que modificó la probabilidad si `used_by_model=false`. Noticias, lesiones, alineaciones y motivación sin identidad/temporalidad verificadas se muestran como desconocidas o pendientes; no como hechos confirmados ni ajustes numéricos.

## 7. Mercado

`market` debe distinguir:
- `status`: `observed`, `stale`, `missing`, `synthetic`, `not_comparable`;
- `provider`, `market_key`, `line`, `outcomes[]`, `fetched_at`, `bookmaker_count`, `normalization_version`;
- `implied_probability` y `no_vig_probability` solo si se calcularon con cuotas reales comparables y outcomes completos.

Una cuota estimada o fallback local nunca se etiqueta `observed`. Si no hay cuota real, se presenta `missing`; no se calcula edge de mercado. No confundir el timestamp de descarga con el último timestamp de actualización que declara el bookmaker.

## 8. Incertidumbre y evaluación

`uncertainty` contiene solo métricas calculadas: `method`, `intervals[]`, `scenario_spread`, `parameter_uncertainty`, `data_quality` y `limitations[]`. Cada valor debe indicar método, unidad y nivel/cobertura cuando aplique. Un score de completitud no es incertidumbre probabilística.

`evaluation` contiene `status` (`evaluated_oos`, `insufficient_oos`, `not_evaluable`, `not_run`), `sample_size`, `holdout_size`, `period`, `metrics[]`, `baseline`, `market_comparison` y `evaluation_version`. No incluir ROI/edge como validación predictiva. No llamar OOS a una muestra in-sample ni a resultados de historial local de navegador.

## 9. Adaptadores iniciales

### SOC shadow

Puede mapear el documento `ShadowPrediction` existente:
- `match_id`, `sport`, `league` y `engine_version` -> identidad/modelo;
- `feature_cutoff`, `predicted_at` -> temporalidad;
- `prediction.home_win/draw/away_win` -> estimación 1X2;
- `prediction.home_xg/away_xg` -> medias esperadas de goles, si la ficha lo explica como proyección del motor;
- `feature_snapshot` y `source_snapshot` -> provenance y cobertura solo hasta donde sus campos lo acrediten;
- `market_snapshot` -> mercado únicamente si contiene observación real, timestamp y estructura completa verificable.

El collector actual no demuestra calibración OOS ni incertidumbre de intervalo. Por tanto, el adaptador no debe inventarlas. Si el envelope no puede demostrar cobertura o integridad temporal de todos los inputs, se degrada a `provisional` o `abstained` según la regla concreta.

### NBA

No crear estimación de probabilidad de ganador/total hasta que el motor la produzca y valide. La evaluación actual de puntos MAE/RMSE puede exponerse como evaluación de magnitud, no como probabilidad ni ventaja de mercado. La recolección sigue bloqueada hasta resolver proveedor y crosswalk de partido.

### Prediction heredada

Solo puede aparecer bajo `execution_mode=operational_legacy`, con una advertencia explícita de que es una salida del pipeline heredado. No convertir sus campos en una salida `validated` del nuevo contrato sin auditar cada campo, su procedencia y la calibración real.

## 10. Criterios de aceptación antes de implementar

1. Validación de esquema estricta, enums cerrados y rechazo de valores no finitos.
2. Identidad canónica y timestamps timezone-aware; ninguna asociación por nombre/fecha solamente.
3. Ausencia representada con null/estado, nunca con cero por defecto.
4. Pruebas de probabilidades, sumas, dominios, unidades y estados.
5. Pruebas de cutoff prepartido y exclusión de datos posteriores.
6. Pruebas de cobertura parcial/error y conflictos de proveedor.
7. Pruebas que demuestren que UI no calcula edge, probabilidades ni confianza por su cuenta.
8. Separación explícita de shadow, legacy y evaluación OOS.
9. La abstención debe permanecer visible y no activar fallback a selección.
10. El adaptador debe ser read-only y no llamar a proveedores ni cambiar el pipeline operativo.

## 11. Secuencia de implementación

1. Revisar este contrato y alinearlo con las estructuras reales de SOC/NBA.
2. Añadir tipos/validadores puros y pruebas offline, sin endpoints ni wiring live.
3. Crear adaptador read-only para SOC shadow con pruebas de provenance y abstención.
4. Exponer una ruta autenticada de lectura solo cuando el envelope sea verificable.
5. Construir ficha SOC con estados y fuentes visibles; retirar cálculos duplicados de UI solo después de mapear los campos.
6. Definir el contrato NBA cuando exista proveedor/crosswalk validado y un motor que produzca magnitudes apropiadas.

**Gate:** este documento no autoriza migraciones, provider calls, backfills, activación de modelos, stake changes, integración live ni despliegue.


## 12. Implementación inicial SOC — 30 de diciembre de 2026

Se añadió `backend/app/engine/soccer_analysis_adapter.py` y su suite offline
`backend/app/engine/test_soccer_analysis_adapter.py`.

- El adaptador recibe explícitamente el registro shadow, identidad canónica del
  partido, IDs de proveedor, estado de cobertura y hora de generación. No consulta
  SQLAlchemy, APIs, proveedores ni la UI.
- Solo acepta SOC/1X2 y valida la salida con el validador compartido
  `validate_analysis_envelope`.
- Conserva `feature_snapshot`, `source_snapshot` y `market_snapshot` bajo
  `provenance`; no los convierte automáticamente en cobertura ni mercado.
- La identidad verificada exige al menos un provider ID explícito. La cobertura
  completa exige dominios no vacíos y todos completos.
- El orden temporal se comprueba con cutoff y predicted_at estrictamente antes
  del kickoff. El adaptador no reescribe timestamps defectuosos: degrada a
  `abstained` y conserva los valores observados.
- Sin evidencia separada de calibración, mercado, incertidumbre o evaluación,
  declara respectivamente `unknown`, `missing`, `not_available` y
  `not_run`. No calcula edge ni unidades.
- El adaptador no está conectado a endpoint, scheduler, UI ni selección operativa.
  No cambia las escrituras ni el ciclo de vida de ShadowPrediction.

Pruebas añadidas: salida completa explícita, cobertura parcial, identidad no
verificada, temporalidad inválida, rechazo de deporte/mercado ajeno, evidencia
de identidad/cobertura ausente, probabilidades inválidas, provider IDs vacíos,
dominios contradictorios y generación anterior a la predicción.

**Validación CI de esta implementación:** pendiente. Los commits de esta fase
no tenían workflow run asociado en la consulta de GitHub; no se afirma que la
suite haya sido ejecutada ni aprobada.


### Proyección del registro ORM (continuación)

Se añadió `shadow_prediction_record_to_mapping(record)`, una proyección explícita
y sin I/O de las columnas actuales de `ShadowPrediction`. Solo extrae ID, deporte,
mercado, versión, timestamps, predicción y snapshots persistidos. No intenta
deducir identidad del partido ni cobertura a partir de `Match.ext_id`,
`fixture_id`, nombres de liga o conteos de snapshots. Esas evidencias siguen
siendo argumentos separados y obligatorios del adaptador principal. Así evitamos
que una futura API o interfaz convierta una coincidencia de IDs en identidad
verificada o una lista de fixtures en cobertura completa.


### SOC identity and coverage evidence groundwork (30 Dec 2026)

Added `backend/app/engine/soccer_analysis_evidence.py` with pure/offline builders:

- `build_soccer_identity_evidence` verifies SOC sport, positive canonical fixture ID, exact `ext_id == af-{fixture_id}`, reciprocal local home/away team IDs, distinct positive API-Football team IDs, and a caller-supplied complete list showing exactly one local Match for that fixture. Missing crosswalk evidence remains unresolved; contradictions become conflict.
- `build_soccer_coverage_evidence` derives three domains from the immutable shadow feature fixture-ID lists: home-team xG history, away-team xG history and league baseline. A domain is complete only when it meets its configured minimum and every fixture has exactly one API-Football `FixtureStatsSync` row in `complete` state, with `provider_omitted == false`, bound to the expected canonical Match ID.
- Missing sync state/canonical crosswalk remains `unknown`; provider omissions and partial syncs remain `partial`; failed or contradictory sync records become `failed`. Duplicate feature fixture IDs fail closed. No count-only inference of complete coverage is allowed.

These functions are intentionally not wired to the database, adapter, endpoint, scheduler, UI or operational selection. A future read-only evidence reader must query the canonical Match/team/sync rows in one consistent DB snapshot and supply the complete fixture-to-Match crosswalk; it must not infer identity from names or kickoff dates. Legacy TeamStat rows without a matching sync-state record therefore remain unknown under this conservative coverage policy, even when the existing xG loader admitted them after its reciprocal-row, score, venue, opponent, source and temporal checks.

Added offline regression tests for exact fixture identity, duplicate crosswalks, team provider-ID collisions, missing state, provider omission, failed state, insufficient history and sync-state-to-Match mismatch. GitHub Actions has not yet reported a run for the new HEAD; tests are not claimed as executed or passing. No migrations, provider calls, backfills, DB writes, model activation, live wiring, stakes, merge or deployment.


#### Follow-up correction: persisted snapshot origins and temporal sync provenance

The SOC writer stores `home_team_fixture_ids` and `away_team_fixture_ids` in `ShadowPrediction.source_snapshot`, while `league_fixture_ids` is in `feature_snapshot`. The coverage builder now reads each from its actual persisted location; it does not assume all fixture IDs share one JSON object.

`FixtureStatsSync` is mutable. A current row updated after a shadow prediction cannot prove the sync state that existed when the prediction was generated. Coverage therefore treats a row as unknown when `updated_at` is missing or later than `ShadowPrediction.predicted_at`. A `complete` state additionally requires a non-null `last_success_at` no later than that prediction timestamp. This is a conservative as-of check, not a substitute for append-only sync history. Existing mutable rows cannot reconstruct overwritten historical states.


The pure composition entry point `build_soccer_analysis_evidence` now assembles the independent identity and coverage results while preserving their separate status fields. It performs no database I/O and does not open, commit or roll back a transaction. A future reader must supply the rows from one consistent read-only database snapshot; no reader has been wired yet because mutable sync rows and multi-query transaction isolation must be handled explicitly rather than implied.

### 31 Dec 2026 — duplicate sync-state ambiguity guard

`build_soccer_coverage_evidence` now distinguishes a missing sync-state row from an ambiguous duplicate:

- No matching row, or no verified canonical fixture crosswalk: `unknown`.
- Exactly one matching row with verified provider, Match binding and as-of timestamps: classify by its recorded state.
- More than one matching row for a fixture in the API-Football-only input set: `failed`.

This rule is intentionally fail-closed. The future read-only DB reader must filter by the exact provider/entity namespace before calling the pure builder and must supply rows from one consistent database snapshot. The helper cannot decide whether multiple rows from different providers are legitimate; those must not be mixed into this API-Football evidence input.

A regression test covers the duplicate-row case. CI run #1160 is pending; no passing result is claimed yet.