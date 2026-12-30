# WolfEdge — auditoría de compatibilidad y dependencias de identidad de fixtures

**Fecha:** 30 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** auditoría estática y propuesta de secuencia. No implementada.

## 1. Objetivo

Determinar qué componentes dependen de la identidad local de `Match`, cuáles almacenan IDs externos directamente y qué debe preservarse antes de introducir un fixture canónico multi-provider. El objetivo es evitar que una futura migración rompa estadísticas, cuotas, predicciones, evaluación o auditoría histórica.

La identidad canónica no debe sustituir de golpe a `Match.id`. La primera fase compatible debe mantener `Match.id` como PK local estable y añadir una capa explícita de identidad/crosswalk y snapshots temporales.

## 2. Mapa de dependencias observado

| Componente | Referencia actual | Comportamiento | Riesgo / requisito |
|---|---|---|---|
| `Match` | PK local; `league/ext_id`; `fixture_id` opcional | `(league, ext_id)` unique | Mantener PK y compatibilidad; no redefinir namespace sin inventario |
| `OddsSnap` | FK `match_id`; unique `match_id/market` | Último snapshot por mercado, reemplazable por fetched_at | La identidad debe resolver antes de upsert; conservar historial de mercado aparte si se necesita backtest de precio |
| `Prediction` | FK `match_id`; unique `match_id/market` | Estado legacy mutable | No migrar/combinar filas de partidos automáticamente |
| `ModelPrediction` | FK `match_id`; unique `match_id/market` | Resultado y parámetros guardados | Mantener snapshots y no reescribir match_id durante merges |
| `ShadowPrediction` | FK `match_id`; unique `match_id/market/engine_version` | Write-once, stake-free | El fixture canónico debe verificarse antes de crear el shadow; conservar referencia local original |
| `HistoricalCorrection` | FK `match_id` + provider + provider_fixture_id | Audit trail de correcciones de resultado | Extender semántica solo mediante eventos nuevos; hoy no cubre calendario/estado/identidad |
| `FixtureStatsSync` | provider + numeric fixture_id; FK match_id | Estado/retry de API-Football | Constraint actual omite sport/product/entity_kind; el ID no puede tratarse como global |
| `TeamStat` | team_id + numeric fixture_id; unique `team_id/fixture_id` | Estadísticas por equipo | No contiene provider en la clave; riesgo de colisión si se amplían proveedores |
| `NBATeamGameObservation` | provider + provider_game_id + provider_team_id + observed_at | Append-only y as-of | Buen patrón de observaciones; falta crosswalk explícito hacia fixture canónico/Match |
| `Top5History/ComboHistory` | JSON payload | Snapshots de presentación | Auditar referencias incluidas en payload antes de cualquier conversión; no reconstruir IDs por nombre |
| `HistoricalSyncState` | provider + sport + competition + data_type + season + window | Ledger operacional | Mantener su clave operacional; no reinterpretar strings como identidad canónica |

## 3. Hallazgos por flujo

### 3.1 Ingesta de calendario, resultados y cuotas

- `upsert_match` busca primero `(league, ext_id)`; si no encuentra fila, puede asociar por mismos equipos y kickoff dentro de ±14 horas. No recibe ni persiste el proveedor como parte de la identidad.
- Cuando encuentra un match por heurística, actualiza kickoff y aplica atributos recibidos sobre la fila. No existe un crosswalk que documente por qué dos IDs externos fueron considerados el mismo evento.
- The Odds API entrega un `ext_id` externo, pero el normalizador no incorpora un namespace persistido en el contrato que llega al upsert.
- Los resultados NBA y cuotas pueden converger en la misma tabla Match por liga/teams/kickoff; la continuidad actual no prueba que ambos IDs correspondan al mismo evento.
- La ingesta SOC histórica usa `af-{fixture_id}`, pero `Match.fixture_id` sigue siendo un entero sin provider en su campo.

**Requisito:** en una futura transición, resolver o crear una asociación externa explícita antes de tocar Match. Si la identidad queda ambigua, rechazar/poner en cuarentena; no fallback a fuzzy matching o proximidad temporal.

### 3.2 Estadísticas SOC

- `TeamStat` identifica cada registro por `(team_id, fixture_id)`, con `fixture_id` numérico y sin provider.
- `FixtureStatsSync` utiliza provider + fixture_id, pero no sport/product/entity_kind en su constraint.
- `fixture_stats_worker` cuenta duplicados por fixture_id dentro de los candidatos y omite casos ambiguos, comportamiento fail-closed útil.
- El worker llama API-Football con el numeric fixture_id y comprueba que las dos filas TeamStat correspondan a los equipos, localía, marcador, fecha y fuente esperados.
- El lector SOC vuelve a validar `Match.ext_id == af-{fixture_id}`, busca matches por fixture_id y exige exactamente uno. Por tanto, una colisión numérica entre proveedores/deportes puede contaminar el dominio de consulta aunque el writer SOC sea específico de API-Football.

**Requisito:** introducir un identificador de fixture namespaced en las claves nuevas de estadísticas/sync, o una FK a una identidad de fixture validada. La migración debe preservar IDs heredados y demostrar que no hay colisiones antes de crear unicidad nueva.

### 3.3 NBA histórico y evaluación

- `NBATeamGameObservation` conserva proveedor, game ID y team IDs externos como texto, con versiones por observed_at.
- El store exige un par recíproco del mismo proveedor/game/fecha/timestamp; el reader selecciona última versión estrictamente anterior a cutoff y mantiene pares completos.
- No existe en este flujo un mapping persistido de `provider_game_id` hacia `Match.id` o fixture canónico.
- La identidad de NBA en el historial offline no debe deducirse por fecha/nombres ni fusionarse con un Match solo porque equipos y hora coincidan.

**Requisito:** mantener este store como evidencia de observación por proveedor; añadir crosswalk fixture separado y validado antes de unir el histórico NBA con partidos, cuotas o predicciones locales.

### 3.4 Predicción, settlement y correcciones

- Predicciones legacy, model y shadow referencian `Match.id`; ese PK local debe permanecer estable.
- Shadow prediction es write-once por match/market/version y guarda snapshots de features, fuentes y mercado.
- El settlement SOC consulta el resultado actual de Match y lo copia al shadow. Si el marcador se corrige después de una liquidación, la fila ya liquidada no se recalcula automáticamente.
- `HistoricalCorrection` conserva correcciones de resultado con proveedor y provider fixture ID, pero no modela una secuencia general de atributos bitemporales.
- `ModelPrediction.result` es un estado compacto; la auditoría del resultado usado debe conservar fuente, versión y cutoff fuera de una mutación opaca.

**Requisito:** nunca mover predicciones a otro `match_id` durante deduplicación. Un merge de fixtures debe dejar redirect/audit y preservar el match local original en registros históricos. Settlement debe guardar referencia de evidencia y versión del resultado usada; cualquier re-settlement posterior debe ser un evento correctivo explícito, no overwrite silencioso.

### 3.5 Cuotas y evaluación de mercado

- `OddsSnap` contiene una única fila por match/market y actualiza el snapshot si la observación entrante es más reciente.
- Esto es suficiente para estado actual de UI, pero no constituye una serie histórica de cotizaciones por casa, línea y momento.
- El `market_snapshot` de ShadowPrediction permite congelar la evidencia utilizada por esa predicción, si el caller la proporciona correctamente.

**Requisito:** antes de backtests de CLV o reconstrucción de precio prepartido, diseñar un event store/odds history append-only con bookmaker, market key, outcome, line, price, provider timestamp, captured_at y fixture crosswalk. No confundir OddsSnap actual con histórico completo.

## 4. Compatibilidad recomendada

1. Mantener `Match.id` como PK local estable y no cambiar FK históricas en la primera fase.
2. Añadir, en diseño futuro, un `canonical_fixture_id` nullable y separado del ID externo, sujeto a revisión y aprobación.
3. Añadir crosswalk namespaced provider/product/sport/entity_kind/external_id con vigencia, recorded_at, evidence y review status.
4. Resolver external IDs a canonical fixture antes de cualquier upsert; unresolved/conflict debe abstenerse.
5. Mantener `Match` como proyección operacional compatible inicialmente. No convertir `league` o `ext_id` automáticamente ni eliminar `fixture_id` legacy.
6. Migrar estadísticas y sync state con claves nuevas namespaced o FK; no usar el numeric fixture_id solo como identidad global.
7. Conservar snapshots históricos de predicción, mercado, fuente y settlement. Los merges no reescriben referencias históricas.
8. Añadir temporalidad a los atributos de fixture antes de usar calendario corregido en backtests.
9. Tratar la historia de cuotas por separado: snapshot actual no sustituye un ledger de cotizaciones.
10. Ejecutar cualquier preflight primero en una copia de staging autorizada y con datos sintéticos. La inspección de filas reales y el backfill requieren autorización separada.

## 5. Matriz de pruebas sintéticas obligatorias

| Caso | Entrada | Resultado esperado |
|---|---|---|
| IDs distintos, mismo evento | proveedor A y B, crosswalk aprobado | Mismo canonical fixture; Match local único |
| IDs distintos, sin evidencia | equipos y kickoff similares | unresolved; no auto-merge |
| ID externo reciclado | mismo namespace/ID en intervalos separados | Resolver por valid_from/recorded_at; conflicto si intervalos ambiguos |
| Colisión numérica | mismo fixture_id numérico en dos namespaces | Sin colisión en tablas namespaced |
| Duplicados locales | dos Match asociados a mismo canonical fixture | Conflict y cuarentena; no elegir primera fila |
| Reprogramación | mismo ID, kickoff cambia | Nuevo snapshot temporal; cutoff anterior ve kickoff anterior |
| Nuevo ID tras aplazamiento | dos IDs para un evento | No merge automático; revisión explícita |
| Cambio de equipos/orientación | corrección home/away | Evento correctivo; no mutar historia previa |
| Resultado corregido | final → marcador corregido | Settlement anterior conserva evidencia; corrección auditable |
| Cuotas tardías | respuesta antigua tras snapshot nuevo | No rollback de OddsSnap; conservar historial si se implementa |
| Shadow repetido | misma match/market/version y mismo payload | Idempotente |
| Shadow alterado | misma clave con payload diferente | Conflict; usar nueva engine_version |
| NBA observación corregida | mismo provider/game/team con observed_at posterior | Reader as-of anterior conserva versión anterior |
| Rollback | fallo entre insert crosswalk y proyección | Transacción atómica; ninguna referencia huérfana |
| Concurrencia | dos providers/upserts simultáneos | Unicidad/locking y conflicto explícito, nunca doble asociación |

## 6. Secuencia propuesta de implementación (no autorizada todavía)

### Fase 0 — decisiones y perfilado
- Aprobar namespace externo y lifecycle de fixture.
- Confirmar reglas de IDs por proveedor mediante documentación/licencia.
- Inspeccionar colisiones/duplicados de manera read-only y autorizada.
- Definir estrategia para legacy rows y matches ya enlazados a predicciones.

### Fase 1 — persistencia aditiva
- Crear catálogo/tabla de fixtures canónicos y crosswalks.
- Añadir FK nullable desde Match o tabla de asociación, manteniendo PK actual.
- Constraints de namespace, temporalidad, append-only, revisión y concurrencia.
- Tests sintéticos PostgreSQL y preflight de colisiones.
- No backfill real por defecto.

### Fase 2 — reader y dual-read controlado
- Reader read-only que resuelva solo crosswalks aprobados y reconstruya as-of.
- Comparar resolución nueva y legacy; discrepancias quedan visibles y no se reparan automáticamente.
- Ingesta permanece en legacy hasta gate explícito.

### Fase 3 — wiring gradual
- Un deporte/proveedor por vez; SOC API-Football primero solo si el namespace queda probado, después NBA con su fuente/crosswalk.
- Activar solo rutas de shadow y evaluación, nunca stakes.
- Mantener rollback a lectura legacy mientras dure la comparación.

### Fase 4 — retirar legacy (muy posterior)
- Solo tras cobertura demostrada, historial temporal, ausencia de conflictos y aprobación.
- No borrar etiquetas ni IDs externos históricos.

## 7. Gates y límites

- [ ] Aprobación del dominio sobre identidad, redirects, reprogramación, lifecycle y settlement correction.
- [ ] Namespace/documentación de cada proveedor verificados.
- [ ] Inspección read-only autorizada de colisiones/duplicados.
- [ ] Diseño de claves namespaced para TeamStat y FixtureStatsSync.
- [ ] Política de snapshots de cuotas y settlement evidence.
- [ ] Tests PostgreSQL de concurrencia, rollback, as-of, corrección y reciclaje.
- [ ] Aprobación explícita de schema/migration.
- [ ] Aprobación separada para cualquier backfill o gasto de proveedor.

No se ejecutó SQL, no se inspeccionaron filas de DB, no se modificaron ORM/constraints/migraciones/runtime, no se hicieron llamadas a proveedores ni backfills. Los escenarios son pruebas propuestas, no resultados ejecutados.
