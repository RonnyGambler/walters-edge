# WolfEdge — auditoría de gates SOC/NBA y siguiente secuencia

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** auditoría estática de código y tests; no es aprobación para migrar ni activar modelos.

## 1. Alcance activo

Esta etapa de desarrollo se limita a:
- **SOC:** xG/Poisson, predicción 1X2 shadow, procedencia de features y evidencia de resultados.
- **NBA:** eficiencia/pace y predicción de puntos por equipo shadow, identidad de fixture, pares de box score y temporalidad.

No se implementan NFL, MLB ni NHL en esta etapa. Su existencia en el alcance futuro no altera esta prioridad.

## 2. SOC — estado observado

### Protecciones que ya existen
- `soccer_walkforward.py` evalúa fixtures SOC finalizados y exige identidad de fixture, scores no negativos, equipos SOC y exclusión de IDs duplicados.
- `soccer_xg_data.py` alimenta el motor con datos verificados y disponibles antes del kickoff; `soccer_walkforward.py` fija el cutoff al kickoff del objetivo.
- `soccer_shadow.py` exige cutoff y predicción pregame, conserva snapshots de features y procedencia, y escribe una predicción shadow inmutable.
- `soccer_shadow_evaluation.py` valida probabilidades y temporalidad de predicción/features frente al kickoff; el reporte se marca `descriptive_only` y no permite activación.
- Tests existentes cubren historia pre-kickoff, insuficiencia de datos, identidad duplicada, score/identidad malformados y temporalidad de shadow rows.

### Gaps que bloquean una evaluación OOS definitiva
1. **Label provenance:** el walk-forward obtiene el outcome desde `Match.home_score/away_score` actuales. No enlaza un `ResultObservation` ni un evento de settlement versionado. Una corrección posterior puede cambiar el label que devuelve una nueva ejecución.
2. **Protocolo:** `soccer_shadow_evaluation.py` utiliza un único split cronológico por fecha, no el protocolo rolling-origin con folds sucesivos y holdout final bloqueado.
3. **Cobertura:** el evaluador de filas shadow cuenta filas válidas/rechazadas, pero no puede reconstruir por sí solo el universo completo de fixtures elegibles que nunca generaron predicción. El reporte debe incluir ese denominador desde una fuente de cobertura.
4. **Comparadores:** el walk-forward actual no compara contra baseline predefinido ni mercado con snapshot pre-kickoff licenciado.
5. **Reglas de resultado:** el settlement actual usa marcador final de Match sin guardar de forma estructurada la evidencia que distingue tiempo reglamentario, prórroga, penaltis o awarded/forfeit.

## 3. NBA — estado observado

### Protecciones que ya existen
- `nba_efficiency_data.py` elige primero la última versión conocida estrictamente antes del cutoff y después aplica fecha/estado; exige pares recíprocos de equipos, estadísticas válidas y muestra mínima.
- `nba_history_reader.py` es read-only, exige proveedor explícito y cutoff con zona horaria, y selecciona la última versión conocida por fixture/equipo.
- `nba_walkforward.py` ordena los equipos de forma determinista, declara que el orden no representa localía y solo reporta MAE/RMSE de puntos.
- Tests cubren pares incompletos, insuficiencia de historia, correcciones de fecha/estado y que una corrección que mueve el target fuera de la ventana no resucite una observación antigua.

### Gaps que bloquean evaluación OOS definitiva
1. **Target identity:** `provider_game_id` agrupa observaciones dentro de un proveedor, pero todavía no existe crosswalk aprobado hacia el `Match` canónico. No debe inferirse por nombres, fecha o marcador.
2. **Venue:** el modelo no tiene evidencia de home/away/neutral. El orden de IDs no es localía. Se mantiene bloqueada la evaluación de ganador, spread y total y cualquier ajuste home-court.
3. **Label provenance:** el walk-forward selecciona la última versión de observación disponible en la base de datos para construir el target final. Es una vista de label vigente, no necesariamente el resultado original conocido al settlement. Debe declararse y enlazarse a evidencia antes de comparar con SOC.
4. **Protocolo:** el evaluador actual no implementa folds rolling-origin ni holdout final bloqueado.
5. **Cobertura/baselines:** MAE/RMSE no incluyen todavía un baseline comparador congelado, incertidumbre por fold ni desglose completo de abstenciones por causa.
6. **Temporalidad de argumentos:** los helpers `_utc` de los walk-forward convierten datetimes naive a UTC, mientras que el reader NBA rechaza un cutoff naive. Debe decidirse y probarse un contrato uniforme para los argumentos públicos; no cambiarlo sin revisar compatibilidad de callers.

## 4. Hallazgo transversal: evidencia de resultados

El worker `shadow_settlement.py` actual:
- procesa solo SOC 1X2;
- requiere Match SOC final, kickoff ocurrido y scores presentes;
- usa bloqueo `FOR UPDATE SKIP LOCKED`;
- congela el primer resultado en `ShadowPrediction.result` y no lo sobrescribe.

Esto protege frente a una segunda liquidación automática, pero no resuelve la procedencia: el resultado se copia de la proyección actual de Match y no conserva referencia exacta a proveedor, observación, hash, normalizador ni revisión. `HistoricalCorrection` guarda algunos cambios de score SOC, pero no forma un lineage de settlement y carece de una referencia completa al payload/evidencia y a la decisión de aprobación.

**Conclusión:** no conectar todavía los resultados actuales de Match a un protocolo OOS definitivo ni comparar métricas SOC y NBA como si sus labels tuvieran la misma política de evidencia.

## 5. Secuencia de trabajo propuesta

### Fase A — pruebas sintéticas, sin esquema nuevo
1. Añadir fixtures sintéticos para corrección tardía de SOC: el resultado original-as-known no cambia y latest-approved se refleja como revisión separada en el diseño.
2. Añadir pruebas NBA de corrección de box score frente a corrección de resultado, manteniendo separadas ambas clases.
3. Añadir casos de conflicto de dos fuentes, identidad de fixture revocada, resultado incompleto y status no final.
4. Añadir pruebas de leakage deliberado para cada lector as-of: observación posterior al cutoff, corrección posterior que cambia status/fecha, y versión antigua que no debe resucitar.
5. Fijar el contrato de datetimes públicos (timezone-aware) frente a timestamps SQLite recuperados (normalización explícita de storage).

### Fase B — diseño y revisión de dominio
1. Aprobar política de resultado SOC por tipo de mercado: regulación, prórroga, penaltis, abandono, reanudación y awarded/forfeit.
2. Aprobar política NBA para resultado final, overtime y correcciones de box score separadas del resultado.
3. Seleccionar fuentes, namespace, precedencia, licencia, retención y published_at/captured_at. No asumir que un proveedor de resultados es oficial.
4. Aprobar lifecycle append-only de observaciones, settlements y revisiones; reviewer/approver; resolución de conflictos; vistas original-as-known y latest-approved.
5. Aprobar crosswalk NBA y evidencia de venue por separado.

### Fase C — implementación solo tras aprobación
1. Implementar reader read-only para evidencia y cobertura.
2. Validar con pruebas sintéticas SQLite y PostgreSQL.
3. Añadir writer/migración aditiva solo después de revisar constraints, idempotencia, locks, rollback y compatibilidad legacy.
4. Conectar el evaluador rolling-origin a labels aprobados y emitir reportes reproducibles por deporte/mercado.
5. Ejecutar sobre datos reales únicamente con autorización, fuente/licencia, presupuesto y ventana definidos.

## 6. Criterios de salida de esta etapa

- SOC: cada evaluación identifica versión del motor, cutoff, snapshot/provenance, label evidence y política de resultado; las métricas rolling-origin incluyen baseline, cobertura, incertidumbre y holdout bloqueado.
- NBA: cada target tiene crosswalk de fixture verificado y pares recíprocos; venue solo se usa con evidencia as-of; la evaluación actual sigue limitada a puntos hasta que se validen tareas adicionales.
- Ambos: labels reproducibles bajo original-as-known y latest-approved, sin mezclar políticas; abstenciones contabilizadas; no activación automática.
- CI: cualquier cambio de runtime/tests debe tener workflow exitoso sobre el SHA de código correspondiente.

## 7. Límites de esta auditoría

Solo se inspeccionó código y tests existentes. No se ejecutaron evaluadores ni consultas a bases de datos; no se consultaron proveedores ni se descargaron históricos; no hubo backfill, gasto, migración, cambio de schema, activación de modelos, stake, deployment, merge ni modificación de `main`.

**Estado:** auditoría estática completada. Las fases B/C siguen sujetas a aprobación de diseño y autorización independiente.
