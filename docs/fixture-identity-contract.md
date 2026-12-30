# WolfEdge — contrato de identidad canónica de fixtures

**Fecha:** 30 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** diseño propuesto, basado en revisión estática. No implementado, no migrado y no autorizado para datos reales.

## 1. Objetivo

Separar la identidad estable de un evento deportivo de los identificadores y atributos con los que cada proveedor lo describe. El contrato debe permitir reconstruir qué partido se consideraba el mismo evento, qué calendario se conocía en cada momento y qué cambios posteriores se recibieron, sin unir partidos por aproximación ni reescribir el pasado.

Este documento no autoriza tablas, migraciones, cambios de ORM, mappings reales, consultas o backfills de proveedores, consumo de créditos, ni integración con motores o UI.

## 2. Hallazgos del código actual

La revisión estática de `Match`, los procesos de ingesta y los workers identifica estas fronteras:

1. `Match` tiene `sport`, `league`, `ext_id`, `fixture_id`, equipos, kickoff, estado y resultado. La unicidad actual es `(league, ext_id)`; no incluye explícitamente proveedor, deporte ni tipo de entidad.
2. El flujo SOC histórico normaliza API-Football como `ext_id = af-{fixture_id}` y busca por `(league, ext_id)`. El campo numérico `fixture_id` no contiene proveedor. El worker de estadísticas usa `(provider, fixture_id)` en `FixtureStatsSync`, pero la clave única tampoco incluye deporte o namespace de producto.
3. La ingesta genérica de cuotas recibe `source` en `NormalizedMatch`, pero `upsert_match/find_match` persiste `league/ext_id` y puede adoptar un partido por equipos y kickoff dentro de una ventana de ±14 horas. No conserva un crosswalk explícito entre IDs de proveedores.
4. El upsert SOC histórico actualiza en la misma fila kickoff y equipos cuando vuelve el mismo ID. Conserva correcciones de marcador final en `HistoricalCorrection`, pero no existe un historial equivalente documentado para reprogramaciones, cambios de estado, cambios de competición o cambios de identidad.
5. La ruta SOC shadow utiliza `Match.id` como identidad local y `Match.league` como contexto de baseline. La evidencia de análisis comprueba `af-{fixture_id}` y unicidad local, pero no constituye todavía un registro bitemporal general de crosswalks.
6. NBA tiene normalización offline de `provider_game_id` como texto, pero la colección shadow permanece bloqueada mientras no exista un mapping verificado entre `Match` y el ID de partido del proveedor.

Estos hallazgos son estáticos; no se inspeccionó una base de datos real ni se ejecutaron consultas de colisiones. No se debe cambiar la constraint actual sin un inventario de datos y un plan de compatibilidad.

## 3. Identidad del evento y namespace externo

### 3.1 Identidad canónica

Cada fixture representa un evento deportivo canónico con un identificador interno estable, opaco e inmutable (`canonical_fixture_id`). No se deriva de nombres, kickoff, competición, temporada, marcador ni del ID de un proveedor.

El ID canónico identifica el evento; no identifica una versión de su calendario ni una respuesta de API. No se recicla. Una corrección de kickoff, estadio, estado o marcador no crea por sí sola un nuevo fixture.

### 3.2 Identidad de registro del proveedor

Un ID externo se interpreta como una clave compuesta, nunca como un entero global:

- proveedor exacto;
- producto/API y entorno o tenant cuando el proveedor los distinga;
- deporte;
- tipo de entidad (`fixture/game/event`);
- ID externo normalizado como texto.

El namespace no incluye automáticamente liga, competición o temporada: incorporarlas a la clave podría convertir un cambio de competición/edición en un evento distinto. Solo se añadirán si la documentación contractual del proveedor demuestra que forman parte de su namespace de IDs.

Conservar el ID original como texto evita perder ceros iniciales, prefijos o formatos futuros. Las reglas de normalización deben estar versionadas y no pueden cambiar silenciosamente la identidad.

### 3.3 Crosswalk de fixture

La asociación proveedor-fixture será un registro temporal y bitemporal, conceptualmente con:

- `event_id` global e inmutable;
- namespace externo completo y `provider_fixture_id`;
- `canonical_fixture_id`;
- tipo de evento: mapping, correction o revoke;
- `supersedes_event_id` cuando corresponda;
- `valid_from` / `valid_to` para el periodo deportivo al que aplica;
- `recorded_at` inmutable para el momento en que WolfEdge conoció el hecho;
- referencia/hash de evidencia, versión del normalizador y estado de revisión.

Un mapping solo participa si está aprobado, su namespace coincide exactamente, su intervalo de validez contiene el instante consultado y `recorded_at < known_at`. Correcciones y revocaciones son eventos nuevos append-only; nunca se actualiza o elimina silenciosamente el mapping anterior. Los objetivos deben existir, pertenecer al mismo namespace y preceder cronológicamente al evento correctivo.

Un ID externo reciclado solo puede mapear a eventos canónicos distintos con intervalos no solapados y evidencia explícita. Si no puede demostrarse el límite temporal, el resultado es `conflict` o `unresolved`, no una selección automática.

## 4. Atributos y snapshots del fixture

La identidad del evento debe mantenerse separada de sus atributos versionados. Como mínimo, cada observación de fixture debe distinguir:

- equipos local/canónicos y su orientación home/away;
- competición canónica y edición/temporada, o estado explícito unknown/unresolved;
- kickoff programado y, cuando exista, kickoff efectivo;
- venue/localía neutral;
- estado raw del proveedor y estado canónico normalizado;
- marcador y tipo de resultado (regular, prórroga, penaltis, awarded, etc.);
- proveedor, timestamp de observación, timestamp de publicación si está disponible, cutoff y versión del normalizador.

Los cambios de atributos deben conservar historial suficiente para reconstruir la vista conocida en un cutoff. El estado actual de `Match` puede seguir siendo una proyección operacional, pero no debe ser la única evidencia para backtests históricos.

## 5. Reprogramaciones y ciclo de vida

### 5.1 Kickoff y reprogramación

Si el proveedor mantiene el mismo ID y confirma que se trata del mismo evento, se conserva el fixture canónico y se registra una nueva observación de calendario. Nunca se interpreta el kickoff actual como el kickoff que se conocía en una fecha histórica.

Si el proveedor asigna un nuevo ID, no se fusiona automáticamente con el anterior por similitud de equipos, competición o proximidad temporal. Se requiere evidencia explícita de continuidad y una asociación revisada. Si el ID antiguo deja de ser válido, su crosswalk se cierra mediante evento correctivo/revocación, no se borra.

### 5.2 Estados

Conservar siempre el estado raw del proveedor y mapearlo mediante una tabla versionada a un vocabulario canónico. El vocabulario mínimo propuesto incluye:

- scheduled;
- delayed / postponed;
- suspended;
- live;
- finished;
- abandoned;
- cancelled;
- awarded;
- unknown.

Los estados específicos de cada deporte pueden ampliar el vocabulario mediante un mapping explícito; no se deben colapsar en `final` o `scheduled` si se pierde información material.

Las transiciones se validan con contexto. Por ejemplo, suspended → live puede ser una reanudación válida; un evento finished no debe volver a scheduled por una respuesta tardía. Una corrección autorizada puede rectificar un estado anterior, pero debe dejar trazabilidad. `abandoned` no significa automáticamente `cancelled`, ni un partido repetido es automáticamente el mismo evento.

### 5.3 Resultado final

El marcador, el periodo de juego y la decisión oficial son atributos con procedencia. Una corrección posterior del resultado genera un evento de corrección que preserva el valor anterior, el nuevo valor, fuente, momento de conocimiento y motivo. La liquidación histórica debe indicar qué resultado oficial y qué versión de evidencia utilizó.

## 6. Duplicados, alias y fusiones

- Dos IDs de proveedores distintos pueden apuntar al mismo fixture canónico solo tras revisión de evidencia de evento, no por nombres/fecha únicamente.
- Dos IDs del mismo proveedor solo pueden apuntar al mismo fixture si el proveedor confirma que son alias/duplicados del mismo evento o existe evidencia equivalente revisada.
- Una fusión de dos IDs canónicos erróneos debe ser append-only: un survivor, redirect explícito y auditado, razón y doble aprobación. No se borran filas ni se reescriben referencias históricas sin plan.
- No se permiten ciclos, múltiples survivors ni redirects ambiguos. Deshacer una fusión exige un evento correctivo, no editar el historial.
- Conflictos de equipos, competición, edición o kickoff no se resuelven por «última escritura gana». La resolución puede quedar pendiente.

## 7. Competición y edición

El fixture debe enlazar a `Competition` y `CompetitionEdition` separadas, según el catálogo definido en `docs/player-identity-persistence-design.md`. El kickoff o el año calendario no determinan la edición. Si solo se conoce la competición, la edición permanece unknown; cualquier análisis que requiera temporada/edición debe abstenerse.

Los cambios de competición, formato o edición se registran como atributos observados y revisados. No se modifica `Match.league` heredado ni se convierte automáticamente a una FK. Las etiquetas históricas usadas por predicciones deben conservarse como snapshots.

## 8. Reconstrucción temporal y cutoff

Para un análisis prepartido generado en `analysis_cutoff`:

1. La identidad canónica y el crosswalk deben ser resolubles con eventos aprobados cuyo `recorded_at < analysis_cutoff`.
2. La versión de atributos de fixture debe ser la última observación elegible conocida antes del cutoff, no la versión actual.
3. La elegibilidad de una observación para el instante deportivo consultado debe respetar su intervalo `valid_from/valid_to`.
4. Correcciones, nuevos IDs y cambios publicados después del cutoff no pueden filtrarse retrospectivamente en la predicción.
5. Si el proveedor no ofrece publication time, `recorded_at` refleja cuándo WolfEdge lo capturó; no se debe afirmar que conoce el momento real en que el proveedor publicó el cambio.
6. Si no se puede reconstruir la identidad o el calendario conocido al cutoff, la salida es unresolved/conflict/abstain y no se repara usando datos actuales.

El registro debe distinguir tiempo del evento, tiempo de observación del proveedor, tiempo de captura por WolfEdge y cutoff de análisis.

## 9. Resolución y resultados fail-closed

Estados separados:

- identity: verified, provisional, unresolved, conflict, revoked;
- fixture attributes: complete, partial, unknown, failed;
- competition/edition: verified, unresolved, unknown, conflict;
- source coverage: complete, partial, unknown, failed;
- lifecycle: scheduled, postponed, suspended, live, finished, abandoned, cancelled, awarded, unknown.

No se debe inferir que un fixture no existe porque un proveedor no lo devolvió. La ausencia de registro solo puede convertirse en ausencia confirmada si hay cobertura de fuente, consulta y ventana verificadas. Una identidad verificada no prueba que los equipos, kickoff, estado, alineación o resultado estén completos.

## 10. Matriz de aceptación SOC/NBA

| Escenario | SOC | NBA | Resultado requerido |
|---|---|---|---|
| Dos proveedores con IDs distintos para el mismo evento | API-Football y fuente de cuotas | Proveedor de box score y Odds API | Mismo canonical ID solo con crosswalk revisado |
| ID externo reciclado | ID de fixture reutilizado | ID de game reutilizado | Intervalos no solapados y evidencia; de lo contrario conflict |
| Reprogramación con mismo ID | Cambio de kickoff | Cambio de tip-off | Mismo evento, nueva observación; cutoff histórico conserva valor anterior |
| Reprogramación con nuevo ID | Nuevo fixture tras aplazamiento | Nuevo game ID | No auto-merge; revisión de continuidad |
| Suspendido/reanudado | Partido suspendido y retomado | Juego suspendido/reanudado | Estado raw + mapping; transición explícita |
| Abandonado/cancelado/awarded | Resultado administrativo | Juego cancelado/forfeit | No colapsar estados ni inventar marcador |
| Corrección de resultado final | Marcador rectificado | Box score/resultado rectificado | Evento correctivo auditable; settlement conserva evidencia usada |
| Cambio de competición/edición | Copa y fase/temporada | Temporada regular, torneo in-season, playoffs | Competition y Edition separados; no inferir por fecha |
| Duplicados locales | Dos Match para un fixture | Dos Match para un game | Conflict hasta revisión; no elegir el primero |
| Datos conocidos después del cutoff | Fixture/horario corregido | Tip-off o estado corregido | Excluir del análisis histórico anterior |

## 11. Gates antes de persistencia o runtime

1. Aprobación de dominio de identidad, estados, alias, reprogramaciones, correcciones y cardinalidades.
2. Documentación contractual de namespace/reciclaje de IDs por proveedor y deporte.
3. Inventario read-only autorizado de colisiones y filas existentes; sin backfill ni modificación.
4. Definir cómo se conserva compatibilidad con `Match`, `FixtureStatsSync`, `TeamStat`, `OddsSnap`, `ShadowPrediction` y referencias históricas.
5. Definir si se necesita una tabla de eventos de fixture, crosswalk separado y proyección actual, sin asumir que una tabla única cubre las tres responsabilidades.
6. Diseñar constraints de namespace, integridad temporal, unicidad, append-only, concurrencia y redirects.
7. Tests PostgreSQL para ID reciclado, doble proveedor, carreras de upsert, corrección de kickoff/estado/resultado, rollback y reconstrucción as-of.
8. Migración aditiva, preflight de colisiones, downgrade/rollback y aprobación explícita.
9. Solo después, un adapter read-only que entregue identidad y atributos con cutoff a los motores. Ningún motor debe resolver fixtures por fuzzy name matching.

## 12. Límites de esta revisión

No se ejecutó SQL ni se consultó base de datos live/staging. No se cambiaron modelos ORM, restricciones, migraciones, resolvers, ingesta, workers, contratos de análisis, predicciones ni UI. No se llamaron APIs deportivas, no se consumieron créditos y no se ejecutaron backfills. Los ejemplos de SOC/NBA son escenarios de aceptación, no evidencia de cobertura real.
