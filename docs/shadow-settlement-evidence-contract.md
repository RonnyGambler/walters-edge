# WolfEdge — contrato de evidencia de resultados y correcciones de settlement

**Fecha:** 30 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** diseño propuesto; no implementado ni migrado.

## 1. Objetivo

Preservar qué resultado se utilizó para evaluar una predicción shadow, qué fuente lo respaldó, cuándo lo conoció WolfEdge y cómo se trataron correcciones posteriores. Una corrección oficial no debe reescribir silenciosamente un resultado de evaluación ya registrado.

Este contrato cubre settlement de predicciones de modelos y no representa liquidación financiera ni autoriza apuestas/stakes live.

## 2. Comportamiento actual observado

### 2.1 Shadow prediction

- `record_shadow_prediction` guarda una predicción write-once por `match_id/market/engine_version`; un retry idéntico es idempotente y un payload distinto produce conflicto.
- `ShadowPrediction.result` y `settled_at` se rellenan posteriormente por `settle_soccer_shadow_predictions`.
- El settlement lee el estado actual de `Match` y copia outcome + marcador + `settlement_method=final_match_score`.
- La consulta solo procesa Match SOC final con kickoff ya ocurrido y score no nulo.
- Si el resultado ya existe, el worker no lo sobrescribe. Esto evita una segunda liquidación automática, pero la tabla no conserva un identificador de evidencia, proveedor, observed_at del resultado ni versión del normalizador.
- `HistoricalCorrection` registra correcciones de resultado con provider, provider_fixture_id, field_name, valores anterior/nuevo y observed_at, pero no está conectado como ledger de correcciones de ShadowPrediction settlement.

### 2.2 Riesgo

La predicción y sus features tienen snapshots/procedencia, pero el resultado de evaluación queda asociado al Match local actual y no a una versión explícita del resultado observado. Si el proveedor corrige el marcador después del settlement:
- la fila shadow conserva el marcador que copió, lo cual es útil;
- no hay una relación explícita desde esa fila al registro/corrección de fuente que justifica el marcador;
- no se distingue claramente «resultado oficial conocido al settlement» de «resultado revisado después»;
- no existe un flujo auditado de re-settlement que permita comparar métricas bajo ambas versiones sin alterar la primera.

## 3. Separar cuatro objetos

1. **Match current projection:** estado operacional actual de fixture; puede cambiar con nueva evidencia.
2. **Result observation:** observación inmutable de resultado por proveedor, namespace, fixture, source timestamp/capture timestamp y normalizer version.
3. **Settlement event:** decisión de evaluación que fija qué observación/versión se utilizó para una predicción.
4. **Settlement correction/revision:** evento posterior que explica una revisión y referencia el settlement previo; nunca actualiza el evento anterior.

El resultado del proveedor no es necesariamente el resultado oficial definitivo. Deben distinguirse estado raw, estado normalizado, evidencia de oficialidad y cobertura de fuente.

## 4. Modelo lógico propuesto

### 4.1 ResultObservation

Campos conceptuales:
- `result_observation_id` global e inmutable;
- `canonical_fixture_id` y `match_id` local nullable/estable cuando se haya resuelto;
- namespace completo provider/product/sport/entity_kind/external fixture ID;
- `status_raw`, `status_normalized`;
- marcador por periodos y final, con tipo de resultado (regulation, overtime, penalties, awarded/forfeit, etc.) cuando aplique;
- `provider_published_at` si la fuente lo ofrece;
- `captured_at` asignado por WolfEdge;
- `valid_from/valid_to` si el proveedor documenta vigencia;
- `normalizer_version`, `source_ref`, `payload_hash`, licencia/retention class;
- estado de evidencia/revisión y reason code.

No persistir payloads completos salvo que licencia y retención lo permitan. Hash sin fuente/referencia no demuestra oficialidad; conservar ambos cuando sea permitido.

### 4.2 SettlementEvent

Campos conceptuales:
- `settlement_event_id`;
- `shadow_prediction_id` y `match_id` local originales;
- `result_observation_id` o referencia a la evidencia exacta;
- `settlement_method` y versión del evaluador;
- outcome, marcador y reglas aplicadas;
- `settled_at` / `known_at`;
- hash/snapshot mínimo de valores usados;
- estado de settlement y reason code.

Una predicción puede tener un primer settlement y revisiones posteriores; el registro inicial permanece inmutable. La clave de idempotencia debe incluir predicción + observación/versión + método, con protección frente a carreras.

### 4.3 SettlementRevision

Evento append-only con:
- `revision_event_id`;
- `supersedes_settlement_event_id`;
- `new_result_observation_id`;
- valores anteriores y recalculados;
- reason code (provider correction, official ruling, mapping correction, evaluator bug, manual review);
- `recorded_at`, source_ref/evidence_hash;
- reviewer/approver cuando corresponda.

Una revisión no borra ni edita el settlement original. La vista vigente puede señalar qué revisión está aprobada, pero las métricas deben poder reconstruirse bajo ambos criterios: original-as-known y latest-approved.

## 5. Temporalidad y métricas

- El primer settlement utiliza solo observaciones conocidas antes de su cutoff de settlement.
- Una corrección capturada después no altera retrospectivamente la métrica publicada como «as-known».
- Se puede calcular una vista «latest approved» separada, etiquetada con versión y fecha de revisión.
- La evaluación walk-forward debe fijar política: score original-as-known, latest-official, o ambos reportados en paralelo. Nunca mezclar silenciosamente.
- Para una predicción, el kickoff, estado y resultado deben reconstruirse por cutoff; no asumir que `Match.status='final'` hoy implica que ya se conocía entonces.
- El evento de corrección debe referenciar el resultado anterior exacto y preservar namespace, fixture y cronología.
- Una corrección de identidad/crosswalk puede invalidar la asociación del resultado al fixture; en ese caso, abstenerse y abrir revisión de identidad, no trasladar automáticamente settlement a otro Match.

## 6. Reglas SOC y NBA

### SOC
- Distinguir 90 minutos + descuento, prórroga y penaltis cuando el mercado/modelo evaluado dependa de ello.
- Un resultado awarded/forfeit no debe convertirse en marcador deportivo regular sin regla explícita.
- Partido abandonado, suspendido o reanudado requiere estado final y resultado oficial inequívocos.
- La fuente API-Football y un resultado oficial alternativo no se consideran equivalentes sin política de precedencia.

### NBA
- Distinguir resultado final tras overtime de marcador al final del tiempo reglamentario si el mercado lo requiere.
- Postponed, cancelled, suspended y forfeit no son un final ordinario.
- Correcciones de box score pueden afectar estadísticas de equipo/jugador, pero no necesariamente el resultado ganador; separar corrección de box score y corrección de resultado.
- Proveedores con IDs diferentes requieren crosswalk aprobado antes de asociar observaciones al Match local.

## 7. Controles e invariantes

1. Append-only para observaciones, settlements y revisiones.
2. FK/referencias exactas y namespace verificado.
3. No self-approval para correcciones de alto impacto; doble aprobación para cambios de identidad o re-asociación de fixture.
4. La primera settlement version no se modifica.
5. No se permite re-settlement automático por el simple cambio de `Match.home_score/away_score`.
6. Idempotencia para mismo input y conflicto para input divergente bajo la misma clave.
7. Concurrencia serializada por prediction/fixture/settlement lineage.
8. El motor evaluador es versionado y reproducible.
9. Los reportes publican si utilizan original-as-known o latest-approved.
10. Los datos ausentes/desconocidos no se convierten en empate, derrota, cancelación ni cero.

## 8. Compatibilidad y migración

- Mantener `ShadowPrediction.result` y `settled_at` como proyección legacy durante una transición, no eliminarlos de inmediato.
- Mantener `HistoricalCorrection` existente; no reinterpretar sus filas sin namespace completo y evidencia.
- Añadir entidades/eventos nuevos solo tras aprobación de dominio, fuente/licencia, esquema y estrategia de compatibilidad.
- Primera fase posible: reader/report read-only que compare el resultado guardado en ShadowPrediction con observaciones aprobadas, sin escribir ni re-settle.
- Migración aditiva y nullable; no rellenar referencias antiguas por inferencia.
- No reescribir `match_id`, predicciones, ledger ni snapshots por deduplicación de fixtures.
- Cualquier carga histórica o proveedor adicional requiere presupuesto, autorización y política de retención aparte.

## 9. Matriz de aceptación

| Escenario | Resultado requerido |
|---|---|
| Primer resultado final confirmado | Crear observación y settlement vinculados a evidencia exacta |
| Retry idéntico | Idempotente, no duplica settlement |
| Mismo fixture, marcador corregido después | Mantener settlement inicial; emitir revisión separada |
| Corrección capturada antes del primer settlement | Utilizar la versión elegible según política y registrar referencia |
| Match final sin fuente/evidencia | No inventar resultado; quedar unresolved |
| Resultado de fixture con identidad conflictiva | Abstenerse; no asociar por equipos/fecha |
| SOC con prórroga/penaltis/awarded | Conservar tipo de resultado y aplicar regla de mercado explícita |
| NBA con overtime | Conservar final y periodos; evaluar mercado con regla específica |
| Dos proveedores discrepan | Mantener ambas observaciones y conflicto hasta resolución |
| Re-settlement tras corrección | Nuevo evento aprobado, sin overwrite |
| Corrección de identidad posterior | Invalidar asociación en vista vigente y revisar; no mover predicciones |
| Métricas históricas | Reportar original-as-known y latest-approved por separado |

## 10. Gates

- [ ] Aprobar definición de resultado final y reglas por mercado/deporte.
- [ ] Definir fuentes oficiales/preferidas, precedencia y licencia/retención.
- [ ] Aprobar lifecycle de observaciones y settlement/revision.
- [ ] Definir quién revisa y aprueba correcciones.
- [ ] Diseñar constraints, writer append-only y concurrency strategy.
- [ ] Crear pruebas sintéticas de corrección tardía, identidad conflictiva, idempotencia y concurrencia.
- [ ] Definir métricas original-as-known/latest-approved y versionado de evaluador.
- [ ] Solo después de aprobación explícita, implementar reader read-only y migración aditiva.

**Estado:** diseño documental. No se modificó runtime, schema, migration, settlement worker ni datos. No se consultaron proveedores, no se ejecutó SQL y no se hicieron backfills.

## 11. Pruebas de regresión del comportamiento actual

Se añadió `backend/tests/test_shadow_settlement_worker.py` para cubrir únicamente el comportamiento ya implementado, sin simular como existente el ledger de evidencia propuesto:

1. El primer settlement SOC 1X2 congela outcome, marcador y `settled_at`; una segunda ejecución es idempotente.
2. Una corrección posterior de `Match.home_score/away_score` no sobrescribe el primer resultado shadow.
3. Estados `scheduled` y `live`, y fixtures cuyo kickoff aún es futuro, no se liquidan.
4. Un cutoff sin zona horaria se rechaza.

La suite usa SQLite en memoria. Estas pruebas verifican el guardrail actual de no-overwrite, no la procedencia completa del resultado. Sigue faltando `ResultObservation`/`SettlementEvent`/`SettlementRevision`, política de fuentes y aprobación de correcciones. No se ha cambiado el worker ni el esquema.
