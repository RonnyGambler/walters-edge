# WolfEdge — propuesta de ciclo de vida de evidencia de resultados SOC/NBA

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** propuesta de persistencia y ciclo de vida para revisión. El subconjunto puro in-memory de observación/resolución está implementado en `backend/app/engine/result_evidence.py`; este cambio no aprueba ni implementa persistencia, reader DB, writer o migración.

## 1. Objetivo y límites

Separar el resultado deportivo observado, la decisión de resolución y la proyección mutable que hoy usa el sistema. El objetivo es que una predicción pueda reconstruirse con la evidencia y la política disponibles en el momento del primer settlement, y que una corrección posterior genere una revisión explícita sin reescribir el pasado.

Esta propuesta cubre Soccer (SOC) y Basketball (NBA). No selecciona proveedor, no declara una fuente oficial, no fija reglas finales de mercado, ni autoriza llamadas API, backfills, migraciones, writer, scheduler, activación o despliegue.

## 2. Diagnóstico del código actual

- `ShadowPrediction.result` y `settled_at` son una proyección mutable dentro de la fila de predicción.
- `settle_soccer_shadow_predictions` copia el marcador actual de `Match`, para SOC 1X2, tras kickoff, y congela la primera escritura. El worker no conserva ID de observación, proveedor, hash del payload, versión de normalizador ni versión de política.
- `HistoricalCorrection` conserva `match_id`, proveedor, fixture ID, nombre de campo, valor anterior/nuevo y `observed_at`. No conserva payload original, hash, published-at, identidad completa del namespace, revisión aprobada ni enlace con un settlement afectado.
- `Match` sigue siendo una proyección operativa mutable. No debe convertirse por sí sola en evidencia histórica autoritativa.
- NBA `NBATeamGameObservation` conserva observaciones versionadas por proveedor/partido/equipo y `observed_at`, pero no existe aún un crosswalk aprobado hacia el Match canónico ni un modelo de evidencia de resultado NBA separado de box score.

## 3. Vocabulario y tiempos

Cada observación debe distinguir, cuando la fuente los proporcione:

- `provider_published_at`: momento declarado por la fuente como publicación/efectividad. Puede faltar y no se infiere.
- `captured_at`: momento en que WolfEdge recibió y persistió la observación; es el reloj de conocimiento del sistema.
- `event_effective_at`: momento deportivo al que se refiere el hecho (por ejemplo, final del partido); no equivale a publicación.
- `known_at`: cutoff de una consulta de reconstrucción; solo incluye observaciones capturadas estrictamente antes del cutoff, salvo política explícita y versionada distinta.
- `approved_at`: momento de aprobación humana de una resolución; no altera cuándo se conocía el dato bruto.

No sustituir un timestamp ausente del proveedor por `captured_at` ni presentar una captura como prueba de publicación previa.

## 4. Capas lógicas propuestas

### A. ResultObservation — observación inmutable

Una fila por payload/versión observada, con:
- namespace completo: provider, product/feed, sport, entity kind y external ID;
- referencia de fixture canónico solo si el crosswalk es único y aprobado;
- payload raw o referencia de almacenamiento inmutable, `payload_hash`, schema/normalizer version;
- `provider_published_at` nullable, `captured_at` obligatorio;
- status raw y normalizado, finality y periodo/segmento;
- valores tipados específicos del deporte;
- cobertura/validity y reason codes.

Reintentar el mismo payload dentro del mismo namespace debe ser idempotente. El mismo identificador de versión con hash distinto es conflicto, nunca overwrite. Una observación corregida se añade como nueva versión y referencia la anterior; no se actualiza la original.

### B. ResultResolution — decisión versionada

Resuelve un conjunto de observaciones para un fixture y una semántica de resultado. Debe guardar:
- referencias exactas a todas las observaciones consideradas y descartadas;
- política/version de resolución;
- resultado normalizado y su semántica;
- estado `resolved`, `unresolved`, `conflict`, `rejected` o `superseded`;
- motivos de decisión, actor/reviewer y timestamps de decisión;
- referencia a la resolución anterior cuando sea revisión.

No establecer precedencia global por proveedor en esta etapa. Hasta aprobar fuente/licencia y política, desacuerdos entre fuentes permanecen como conflicto y producen abstención.

### C. SettlementEvent — primer settlement inmutable

Debe registrar la predicción, el fixture/crosswalk usado, la resolución exacta, la política de mercado, el engine version, el cutoff de conocimiento y el resultado derivado. La unicidad lógica debe impedir un primer settlement duplicado. El evento no se edita ni elimina.

La proyección `ShadowPrediction.result/settled_at` puede seguir existiendo temporalmente por compatibilidad, pero debe derivarse del evento y no ser una fuente de verdad paralela. No introducir esta sincronización hasta aprobar el diseño de transición.

### D. SettlementRevision — revisión append-only

Una corrección aprobada genera una revisión nueva que referencia el SettlementEvent original y la nueva ResultResolution. Registra motivo, evidencia, actor, reviewer independiente, política, timestamps y efecto en evaluación. No reemplaza ni borra el primer evento.

Las revisiones pueden corregir una observación, un crosswalk, una regla de mercado o una resolución. Deben distinguir explícitamente la clase de cambio; una corrección de box score que no cambia el resultado ganador no debe crear una revisión de ganador.

## 5. Vistas reproducibles

- **original-as-known:** reconstruye exactamente el evento, evidencia, crosswalk y política utilizados en el primer settlement. Es inmutable incluso tras nuevas observaciones o revisiones.
- **latest-approved:** devuelve la última revisión aprobada hasta un `known_at` solicitado. Si no hay revisión aprobada, devuelve el original.
- **current-operational:** proyección operativa actual, separada de ambas vistas históricas.

Cada reporte debe declarar qué vista usa. No comparar métricas que mezclen vistas o políticas de label distintas. Una nueva revisión no modifica un reporte histórico ya emitido; genera una versión nueva del reporte con lineage explícito.

## 6. Resolución de conflicto y precedencia

Propuesta conservadora:
1. Validar namespace, identidad, cobertura, status, finality y semántica.
2. Excluir observaciones no disponibles en el `known_at` requerido.
3. Mantener separadas todas las observaciones válidas por proveedor/feed.
4. Si concuerdan en identidad y resultado, la resolución puede referenciarlas conjuntamente, bajo política versionada.
5. Si discrepan, no aplicar «último feed gana» ni «proveedor A siempre gana» sin decisión aprobada; estado conflict y abstención.
6. Si falta publicación del proveedor, reflejar esa incertidumbre; `captured_at` solo prueba conocimiento interno desde la captura.
7. Una fuente inválida no se borra: queda referenciada con reason code y auditoría.

Una futura política podría definir jerarquía por mercado/competición, pero requiere evaluación de cobertura, licencia, estabilidad, correcciones y aprobación explícita.

## 7. Reglas específicas por deporte pendientes de aprobación

### Soccer
- Distinguir 90 minutos + añadido, prórroga y tanda de penaltis.
- Definir semántica del mercado 1X2 y de cada mercado por separado.
- Mantener abandoned, suspended, postponed, awarded/forfeit y resumed como estados distintos.
- No convertir goles faltantes en cero ni derivar resultado normal desde un estado ambiguo.

### Basketball
- Distinguir score final incluyendo overtime de estadísticas por periodo.
- Separar resultado del partido de correcciones de box score.
- No habilitar winner/spread/total ni home-court hasta disponer de crosswalk y evidencia de venue/home-away/neutral.
- Dos filas de equipo deben ser recíprocas y corresponder al mismo fixture y versión compatible.

## 8. Correcciones, reversals y aprobación

- Las observaciones originales son append-only.
- Una corrección añade nueva observación con hash y referencia a la versión corregida, si la fuente permite identificarla.
- Una resolución nueva no borra la anterior; la marca como superseded mediante evento/revisión.
- Cambios que alteran un label ya evaluado requieren reviewer distinto del autor (two-person rule).
- La aprobación registra actor, rol, timestamp, razón, evidencia y policy version.
- Si se revoca un crosswalk, se bloquean nuevas asociaciones; no se trasladan settlements existentes automáticamente. Se abre revisión explícita.
- Si una corrección revierte otra, se registra como nueva revisión que referencia ambas; nunca se elimina el historial.
- Conflictos sin resolver generan abstención y quedan en cola de revisión, no se elige silenciosamente un resultado.

## 9. Pruebas de aceptación antes de writer/migración

1. Idempotencia por namespace + version key + payload hash.
2. Rechazo de mismo version key con payload distinto.
3. Queries as-of con published/captured/effective timestamps separados.
4. Corrección tardía que no cambia original-as-known.
5. Latest-approved solo cambia tras revisión aprobada.
6. Conflicto entre fuentes produce abstención.
7. Crosswalk revocado no reasigna resultados ni predicciones.
8. Revisión de box score sin cambio de ganador no revisa el outcome.
9. Dos revisores/roles y prevención de self-approval.
10. Concurrencia, retry, rollback y equivalencia lógica SQLite/PostgreSQL.
11. Integridad referencial de observación → resolución → settlement → revisión → reporte.
12. Compatibilidad de transición con proyección legacy sin doble fuente de verdad.

## 10. Decisiones que siguen abiertas

Antes de implementar, el usuario/dominio debe aprobar:
- fuentes y feeds permitidos, licencia, retención y presupuesto;
- namespace exacto y reglas de crosswalk;
- política de publicación/captura y cutoffs;
- semántica de resultado por mercado SOC y NBA;
- jerarquía/precedencia o abstención ante conflicto;
- roles de reviewer/approver y reversals;
- política de transición y compatibilidad con `Match` y `ShadowPrediction`.

## 11. No incluido

No se ha añadido ORM, schema, migración, writer, reader runtime, endpoint, scheduler, provider adapter, backfill, descarga ni dato real. No se han modificado `main`, predicciones/stakes live, modelos activos ni despliegue.

**Estado:** propuesta para revisión de dominio. La siguiente implementación, si se aprueba, debe empezar por un reader read-only y tests sintéticos, no por un writer.
