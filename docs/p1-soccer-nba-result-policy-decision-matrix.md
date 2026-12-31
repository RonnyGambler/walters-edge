# WolfEdge — matriz de decisión de resultados y settlement SOC/NBA

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** propuesta técnica de política; no establece todavía una fuente oficial ni autoriza migración o settlement operativo.

## 1. Decisión arquitectónica recomendada

Adoptar un modelo de evidencia append-only y separar cuatro conceptos:

1. **Observación de proveedor:** qué publicó/entregó una fuente y cuándo WolfEdge lo capturó.
2. **Resolución de resultado:** qué resultado se considera válido para una semántica concreta, con política versionada.
3. **Settlement inicial:** qué label se utilizó para una predicción en su primera evaluación.
4. **Revisión:** cómo una corrección aprobada cambia la vista vigente sin borrar el settlement original.

No se debe usar la fila mutable `Match` como evidencia final ni usar el último registro disponible en la base de datos como sustituto de una vista histórica `as-of`.

### Alternativas consideradas

| Enfoque | Ventaja | Riesgo | Decisión |
|---|---|---|---|
| Seguir copiando el resultado actual de `Match` | Cambio mínimo | No conserva fuente, hash, versión ni corrección; una nueva evaluación puede reconstruir otro label | Rechazado como solución final |
| Elegir siempre el último dato del proveedor | Fácil de implementar | Mezcla conocimiento actual con histórico; conflictos y cambios de status pueden alterar labels retrospectivamente | Rechazado |
| Observaciones inmutables + resolución versionada + settlement/revisión append-only | Reproducible, auditable, permite conflicto y abstención | Más estructura y gates de dominio | **Recomendado** |

## 2. Tiempos: reglas comunes

| Campo | Significado | Regla |
|---|---|---|
| `provider_published_at` | Publicación declarada por proveedor | Nullable; no inventar ni derivar de captura |
| `captured_at` | Captura persistida por WolfEdge | Obligatorio; reloj de conocimiento del sistema |
| `event_effective_at` | Momento deportivo al que se refiere el hecho | Separado de publicación/captura |
| `known_at` | Cutoff de reconstrucción | Incluir solo observaciones capturadas estrictamente antes del cutoff |
| `approved_at` | Aprobación humana de resolución/revisión | No reescribe cuándo se conoció el dato bruto |

Si `provider_published_at` no existe, la evidencia puede ser utilizable para la vista de conocimiento interno desde `captured_at`, pero no puede afirmar que el proveedor la había publicado antes.

## 3. Matriz SOC

| Caso | Tratamiento propuesto | Efecto en 1X2 | Estado |
|---|---|---|---|
| Final ordinario con score completo | Guardar score y estado exacto como observación | Resolver solo si la regla 1X2 aprobada define el periodo aplicable | Pendiente de política de mercado |
| 90 minutos + añadido | Conservar separado de prórroga/penaltis | Candidato natural para una regla de tiempo reglamentario, no asumirla | Requiere aprobación |
| Prórroga | Conservar score y periodo por separado | No sumar automáticamente al 1X2 | Requiere aprobación |
| Penaltis | Conservar resultado de tanda aparte del score de juego | No convertir la tanda en goles de partido | Requiere aprobación |
| Abandoned/suspended | Estado no final ordinario | Abstenerse hasta regla explícita | Conservador |
| Postponed/rescheduled | No es resultado | No settlement | Conservador |
| Awarded/forfeit | Conservar resultado administrativo y motivo si existe | No tratar como final ordinario | Requiere aprobación |
| Score incompleto o inconsistente | Evidencia incompleta/conflictiva | Abstención | Conservador |
| Corrección posterior de score | Nueva observación y nueva resolución | Settlement original intacto; revisión solo aprobada | Recomendado |
| Dos feeds en desacuerdo | Conservar ambos y abrir conflicto | No aplicar «último gana» | Recomendado |

**Regla propuesta:** el mercado 1X2 no debe resolverse hasta que su definición de periodo (reglamentario u otra) y tratamiento de partidos abandonados/awarded esté versionada. No extrapolar esta regla a handicap/totals.

## 4. Matriz NBA

| Caso | Tratamiento propuesto | Efecto | Estado |
|---|---|---|---|
| Dos filas de equipo recíprocas, final, mismo game/date | Validar pareja y conservar ambas | Candidato a resultado final | Requiere crosswalk aprobado |
| Overtime | Mantener score final y periodos diferenciados | El mercado debe definir si incluye overtime | Requiere aprobación |
| Corrección de puntos de box score sin cambio de ganador | Nueva observación de box score | No revisar winner automáticamente | Recomendado |
| Corrección que cambia ganador | Nueva resolución de resultado | Settlement original intacto; revisión append-only | Recomendado |
| Una fila ausente o no recíproca | Pareja incompleta/conflictiva | Abstención | Conservador |
| Postponed/cancelled/suspended/forfeit | Estado distinto de final ordinario | Abstención hasta regla específica | Conservador |
| Game ID sin crosswalk interno | Identidad unresolved | No asociar por nombre/fecha/score | Conservador |
| Venue/home-away/neutral ausente | Contexto de sede unknown | No publicar winner/spread/total ni usar home-court | Conservador |
| Dos proveedores discrepan | Conservar ambas observaciones | Conflicto, abstención | Recomendado |

**Regla propuesta:** mantener la evaluación NBA actual limitada a precisión de puntos por equipo. No derivar localía del orden determinista de IDs. El resultado de ganador y mercados derivados requieren identidad y venue con evidencia independiente.

## 5. Qué significa «original-as-known» y «latest-approved»

- **original-as-known:** label, observación, identidad y política que se usaron en el primer settlement. No cambia con correcciones posteriores.
- **latest-approved:** última resolución/revisión aprobada hasta un cutoff solicitado. Si no hay revisión aprobada, devuelve el original.
- **current-operational:** estado operativo actual; nunca se debe confundir con las dos vistas históricas.

Cada evaluación debe declarar qué vista usa. Los reportes basados en distintas vistas o versiones de política no se deben mezclar en una misma métrica.

## 6. Mapeo a pruebas existentes y faltantes

| Área | Cobertura existente verificada | Falta antes de reader/writer |
|---|---|---|
| Settlement SOC | `test_shadow_settlement_worker.py`: primer settlement, idempotencia, corrección posterior de Match no sobrescribe, no-final/futuro, cutoff, límites, scores inválidos, sport/market | Evidencia vinculada, falta de observación, dos feeds en conflicto, periodos/awarded, original-as-known vs latest-approved |
| Concurrencia SOC | `test_shadow_settlement_postgres.py`: `SKIP LOCKED`, retry después de liberar lock | Dos workers compitiendo por mismo settlement event/revision y unique idempotency key |
| Evaluación SOC | `test_soccer_shadow_evaluation.py`: vector de probabilidades, Brier/log loss, split cronológico por fecha, temporalidad de features/prediction/settlement, mínimo OOS descriptivo | Labels as-of, evidencia/finality, correcciones, cobertura del universo elegible, rolling-origin y baseline |
| Evidencia/features SOC | `test_soccer_analysis_evidence.py` y `test_soccer_analysis_reader.py` | Enlazar labels a evidencia de resultado sin usar Match mutable |
| Reader NBA | La suite visible de tests relacionados no contiene un archivo dedicado a evidencia de resultados NBA; los tests de reader SOC cubren otro dominio | Tests específicos de resultado NBA, identidad/crosswalk, overtime, conflicto y revisión |
| Evaluación NBA | `nba_walkforward.py` implementa evaluación de puntos; no he verificado todavía el nombre ni el alcance de su suite de tests | Target original-as-known, as-of label, venue separado, corrección de box score vs resultado |
| Storage | Tests PostgreSQL ya cubren migraciones y locks generales; settlement SOC tiene integración | Equivalencia de constraints/JSON/time, idempotencia de observaciones y lineage de revisiones |

No se marca como cubierto ningún caso que solo esté descrito en una especificación.

## 7. Secuencia recomendada de implementación

1. **Contrato puro y fixtures sintéticos:** definir estructuras tipadas para observación/resolución y validadores sin DB ni proveedor. Test-first.
2. **Reader read-only:** consulta por namespace, cutoff y estado; no escribe ni resuelve conflictos automáticamente.
3. **Pruebas PostgreSQL:** constraints, concurrencia, JSON null, timestamps y referencias.
4. **Diseño de persistencia:** solo cuando el reader y el contrato de dominio sean estables; migración aditiva y rollback.
5. **Writer append-only:** idempotencia por namespace/version/hash, nunca update/delete de observaciones.
6. **Integración del evaluador:** labels original-as-known/latest-approved, cobertura, abstención, baselines y rolling-origin.
7. **Datos reales:** solo tras definir fuentes/licencia/retención/presupuesto y ejecutar autorización de adquisición.

## 8. Gates que permanecen abiertos

- [ ] Definir oficialmente la semántica SOC 1X2: tiempo reglamentario, prórroga, penaltis, abandonados y awarded.
- [ ] Definir NBA final/overtime y separación de box score vs resultado.
- [ ] Aprobar proveedores/feed, namespace, licencia, retención y límites de adquisición.
- [ ] Aprobar precedencia o política de conflicto/abstención por mercado.
- [ ] Aprobar roles, doble revisión, reversals y auditoría.
- [ ] Aprobar crosswalk NBA; venue se mantiene como evidencia separada.
- [ ] Revisar contrato y tests del reader antes de crear writer/migración.

## 9. Alcance y seguridad

Esta matriz no crea ORM, tablas, migraciones, endpoints, scheduler ni proveedor; no ejecuta consultas de base de datos, backfills o evaluaciones con históricos reales. No activa modelos, stakes, ni deployment. Todo el trabajo permanece en `staging/p0-security`; `main` no se modifica.

**Conclusión:** la protección idempotente del settlement actual es útil, pero no equivale a evidencia reproducible. La siguiente frontera técnica debe ser un contrato de lectura as-of con abstención explícita, antes de persistir o automatizar revisiones.


## 10. Avance de implementación verificado

- Implementado `backend/app/engine/result_evidence.py` como contrato puro in-memory; no es un reader de base de datos.
- Implementadas las 14 pruebas de `backend/tests/test_result_evidence_contract.py`: cutoff estricto, timestamps aware, inmutabilidad, corrección de finality, acuerdo/conflicto multi-provider, payload conflictivo, identidad ausente, publicación/captura separadas, deduplicación exacta y aislamiento por deporte.
- CI #1171, run `52990020116`, sobre SHA `94c670e8d49d8f93877259aa672c5f97f826fd88`: 831 passed, 1 warning, 7 subtests passed.
- El siguiente gate sigue siendo el reader DB read-only con crosswalk/coverage aprobados. No hay ORM, migration, provider, backfill, settlement writer ni integración de evaluación.
