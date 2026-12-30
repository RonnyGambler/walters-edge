# WolfEdge — contrato de datos individuales (diseño, no migración)

**Fecha:** 30 de diciembre de 2026  
**Rama objetivo:** `staging/p0-security`  
**Estado:** propuesta técnica para revisión; no implementada en modelos ni base de datos.

## 1. Objetivo y límites

Definir un contrato estable para incorporar datos individuales de fútbol (SOC) sin contaminar el pipeline actual ni crear afirmaciones temporales que el proveedor no permite demostrar. Este contrato separa cuatro conceptos que hoy están mezclados o ausentes:

1. identidad de jugador y sus identificadores por proveedor;
2. rendimiento individual por partido;
3. snapshots de alineaciones y estado de publicación;
4. reportes de lesión/ausencia y su historial.

No se crea un modelo de impacto ni se habilitan stakes. NBA queda fuera de la primera implementación hasta seleccionar proveedor y validar su crosswalk de partidos/jugadores. No se propone migración hasta que se aprueben los campos, licencia y cobertura reales.

## 2. Reglas invariantes

- **IDs antes que nombres.** El nombre sirve para visualización y revisión humana; nunca es clave de unión.
- **No fuzzy matching automático.** No unir por nombre, apodo, dorsal, equipo o fecha. Un vínculo ambiguo queda en cuarentena.
- **IDs con namespace.** Un `provider_player_id` solo es único dentro de `provider` (y deporte si el proveedor reutiliza IDs entre deportes).
- **Equipo y competición contextuales.** El jugador puede cambiar de equipo; la relación jugador-equipo debe llevar intervalo/temporada y no sobrescribir el pasado.
- **Append-only.** Correcciones, nuevos snapshots y cambios de estado insertan nuevas observaciones. No se actualizan ni borran observaciones históricas para reflejar el último estado.
- **Tiempo honesto.** `observed_at` indica cuándo WolfEdge recibió/registró el dato. `provider_published_at` solo se rellena si el proveedor aporta evidencia explícita. No se copia `observed_at` en ese campo.
- **No hay disponibilidad inferida.** Una respuesta vacía, jugador ausente o campo nulo no significa «sano», «no convocado» ni «cero minutos».
- **Cobertura explícita.** Cada extracción debe guardar si el endpoint está cubierto, no cubierto, aún no publicado, vacío sin explicación, error o parcial.
- **Separación por deporte.** Compartir identidad/provenance/temporalidad; mantener métricas tipadas específicas SOC/NBA. No convertir estadísticas de fútbol en columnas genéricas de baloncesto.

## 3. Entidades propuestas

### 3.1 `players` — identidad canónica interna

| Campo | Tipo conceptual | Regla |
|---|---|---|
| `id` | PK interna | Inmutable; no derivada del proveedor. |
| `display_name` | texto | Nombre preferido de presentación, no clave. |
| `created_at` | timestamptz | Alta en WolfEdge. |

No almacenar fecha de nacimiento, nacionalidad u otros datos personales si no son necesarios para la finalidad del modelo.

### 3.2 `player_provider_ids` — crosswalk versionado

| Campo | Tipo conceptual | Regla |
|---|---|---|
| `id` | PK interna | Identificador del vínculo. |
| `player_id` | FK `players.id` | Jugador canónico. |
| `sport` | enum/texto validado | `SOC` en la primera fase. |
| `provider` | texto | Ej. `api_football`. |
| `provider_player_id` | texto | Preservar como texto para no asumir formato/longitud futura. |
| `valid_from`, `valid_to` | fechas nullable | Vigencia conocida; no asumir continuidad entre temporadas. |
| `verification_status` | enum | `verified`, `pending`, `rejected`. Solo `verified` puede entrar al pipeline. |
| `evidence_ref` | texto nullable | Referencia a evidencia revisable, sin credenciales. |
| `observed_at` | timestamptz | Cuándo se creó/revisó el vínculo. |

Restricción candidata: unicidad de `(sport, provider, provider_player_id, valid_from)`; impedir dos vínculos `verified` solapados para el mismo ID proveedor. No imponer unicidad global de `player_id` por proveedor: un jugador puede tener varios IDs en distintas fuentes.

**Resolución:** API-Football expone `player.id` en los endpoints documentados de lineups, fixture player stats e injuries. El adaptador de lesiones ahora conserva `player_api_id` y `team_api_id` hasta la salida del proveedor; la proyección legacy `InjuryRec` todavía no persiste esos IDs y no debe usarse como crosswalk. No se crea ningún vínculo canónico automáticamente. Los nombres solo pueden sugerir candidatos a revisión.

### 3.3 `player_game_observations` — rendimiento por partido

Una fila representa una versión observada de las estadísticas de un jugador en un partido, no la «verdad final» mutable.

| Campo | Tipo conceptual | Regla |
|---|---|---|
| `id` | PK interna | Inmutable. |
| `sport`, `competition`, `season` | texto validado | Contexto deportivo explícito. |
| `provider` | texto | Fuente del registro. |
| `provider_game_id` | texto | ID del partido en esa fuente. |
| `provider_team_id` | texto | Equipo del jugador en ese partido. |
| `provider_player_id` | texto | ID de jugador de la misma fuente. |
| `match_id` | FK nullable | Solo tras crosswalk de partido verificado. |
| `player_id` | FK nullable | Solo tras crosswalk de jugador verificado. |
| `game_started_at` | timestamptz | Fecha/hora del partido según la fuente normalizada. |
| `observed_at` | timestamptz | Momento de captura en WolfEdge; obligatorio. |
| `provider_published_at` | timestamptz nullable | Solo si la fuente lo proporciona de forma verificable. |
| `normalizer_version` | texto | Versión del adaptador que produjo los campos. |
| `coverage_status` | enum | `complete`, `partial`, `empty_unknown`, `not_covered`, `provider_error`. |
| `stats_schema_version` | texto | Versión del contrato específico del deporte. |
| `stats` | JSON validado o columnas específicas | Datos brutos tipados; no imputar nulos a cero. |
| `payload_hash` | texto | Hash para deduplicación/auditoría, no sustituto de identidad. |
| `source_ref` | texto nullable | Referencia al snapshot, sujeta a licencia/retención. |

Clave de idempotencia candidata: `(provider, provider_game_id, provider_player_id, observed_at, normalizer_version)`. Si el proveedor entrega dos equipos con el mismo jugador/partido, la fila se rechaza salvo que la fuente documente explícitamente el caso. El equipo debe coincidir con uno de los dos equipos validados del fixture.

**Campos SOC documentados:** `games.minutes`, `games.position`, `games.rating`, `games.captain`, `games.substitute`, y bloques ofensivos/defensivos de `GET /fixtures/players?fixture={id}`. Cada métrica puede ser nula; el normalizador debe conservar esa diferencia. No se fija aquí una lista exhaustiva de columnas porque el proveedor puede ampliar bloques y no todos aplican a cada posición.

### 3.4 `lineup_snapshots` — alineaciones inmutables

| Campo | Tipo conceptual | Regla |
|---|---|---|
| `id` | PK interna | Inmutable. |
| `match_id` | FK nullable | Solo fixture crosswalk verificado. |
| `provider`, `provider_game_id` | texto | Identidad de fuente/partido. |
| `provider_team_id` | texto | Equipo en la respuesta. |
| `observed_at` | timestamptz | Captura local. |
| `provider_published_at` | timestamptz nullable | Solo con evidencia. |
| `formation`, `coach_provider_id` | nullable | No asumir disponibilidad. |
| `starting_xi`, `substitutes` | JSON validado | Cada miembro debe conservar provider player ID, nombre, dorsal y posición cuando existan. |
| `coverage_status` | enum | Estado de cobertura de abajo. |
| `is_confirmed` | boolean | Derivado por regla estricta; nunca solo por HTTP 200. |
| `normalizer_version` | texto | Versión del parser. |

Estados: `covered_confirmed`, `covered_provisional`, `not_yet_published`, `not_covered`, `empty_unknown`, `provider_error`, `partial`.

Para SOC, `is_confirmed=true` exige respuesta válida para ambos equipos, IDs de equipo coincidentes con el fixture, XI no vacío y todos los IDs de jugador presentes y únicos dentro de cada XI. Si falta un equipo, el estado es `partial`; si la respuesta es vacía, `empty_unknown` salvo que el proveedor indique explícitamente que aún no se publicó. No inferir titulares por alineaciones antiguas.

### 3.5 `injury_report_observations` — historial de lesiones

Cada fila es una observación del reporte, no un estado mutable del jugador.

Campos mínimos: `sport`, `competition`, `season`, `provider`, `provider_league_id`, `provider_fixture_id` nullable, `query_date`, `provider_player_id`, `provider_team_id`, `match_id` nullable, `status_raw`, `reason_raw`, `observed_at`, `provider_published_at` nullable, `valid_until` nullable, `coverage_status`, `normalizer_version`, `payload_hash`.

No sobrescribir el historial al refrescar. Si un jugador desaparece de la respuesta posterior, registrar el resultado de cobertura del endpoint; no insertar un estado «available» salvo que la fuente lo afirme explícitamente. La consulta de lesiones debe conservar también el contexto de extracción (liga proveedora, temporada y fecha consultada); si el payload incluye un fixture ID, conservarlo como ID del proveedor y no convertirlo en `match_id` sin crosswalk verificado. Mantener el mapeo de estados normalizados separado del valor bruto. El modelo actual `InjuryRec` seguirá siendo una proyección operativa legacy hasta que el historial tenga cobertura y pruebas suficientes.

## 4. Reglas temporales para evaluación OOS

- Para una predicción con `feature_cutoff = T`, ninguna observación puede tener `observed_at >= T`.
- Si `provider_published_at` existe, exigir también `provider_published_at < T`.
- Si se importa historia retrospectiva sin timestamp verificable de publicación, esa fila puede servir para análisis descriptivo post-partido, pero **no** para reconstruir un feature prepartido histórico.
- Una observación recogida hoy de un partido antiguo no se vuelve disponible retroactivamente por tener `game_started_at < T`.
- Una corrección posterior genera nueva versión; nunca reemplaza el snapshot anterior.
- Separar `game_started_at` de `observed_at`; no ordenar por fecha del partido para resolver qué información se conocía.
- Los joins requieren crosswalk verificado y validación de que el equipo del jugador pertenece al fixture. Cualquier ambigüedad produce abstención.

## 5. Contrato de importación offline

El importador inicial debe aceptar JSON fixtures locales, sin cliente HTTP ni dependencias de credenciales. Debe:

1. validar tipos, IDs, timestamps timezone-aware y versión de schema;
2. rechazar IDs ausentes, duplicados y equipos ajenos al partido;
3. conservar nulos como nulos, no como cero;
4. insertar una nueva versión si cambia el payload/hash o el normalizador;
5. ser idempotente al repetir exactamente el mismo snapshot;
6. rechazar una corrección que intente mutar una fila ya persistida;
7. guardar el estado de cobertura incluso cuando el endpoint no devuelve jugadores;
8. probar aislamiento entre competiciones/temporadas y evitar colisiones de IDs entre proveedores.

No añadir todavía el importador a workers ni al ciclo de 30 minutos. Primero construir tests con payloads sintéticos documentados y validar el contrato sin red.

## 6. Gates antes de migración/ingesta

- [ ] Confirmar licencia y retención de payloads para cada endpoint.
- [ ] Verificar coverage por cada liga-temporada prioritaria desde documentación/cuenta; no asumir que el flag de cobertura garantiza cada fixture.
- [ ] Definir el crosswalk de fixture API-Football ↔ `Match` usando ID provider exacto, competición y equipos recíprocos.
- [ ] Definir el crosswalk de jugador con IDs de proveedor y revisión de casos ambiguos.
- [ ] Fijar esquema de métricas SOC versionado y política de nulos.
- [ ] Añadir pruebas de append-only, duplicados, correcciones, coverage vacío/parcial y temporalidad.
- [ ] Ensayar migración solo en PostgreSQL de CI y SQLite tests; ninguna DB de producción.
- [ ] Mantener la captura desactivada hasta que exista presupuesto explícito y un límite de peticiones aprobado.
- [ ] Medir cobertura efectiva en una muestra autorizada antes de calcular contribución/minutos o impacto.

## 7. Secuencia de implementación recomendada

1. **SOC identity/crosswalk:** preservar los IDs de jugador ya presentes en respuestas, con pruebas unitarias del normalizador y sin red.
2. **Fixtures offline:** crear muestras sintéticas anonimizadas/pequeñas para lineups y player stats; no copiar datos sujetos a licencia.
3. **Schema + migration:** solo tras aprobar el contrato y confirmar la cobertura/licencia.
4. **Offline importer:** validación, idempotencia y append-only; sin workers.
5. **Shadow data capture:** habilitar únicamente tras presupuesto y fuente autorizados.
6. **OOS evaluation:** baseline por posición/minutos, con abstención cuando no haya datos verificables.
7. **NBA:** iniciar diseño propio solo tras proveedor elegido y crosswalk validado.

## 8. Estado y restricciones

Este documento no cambia el código, el esquema ni los modelos. No se han hecho llamadas a proveedores, descargas, backfills, consumo de créditos, migraciones, cambios de stakes ni activaciones. No se asignan coeficientes ni valoraciones a jugadores. La implementación sigue bloqueada por cobertura efectiva, licencia, crosswalk y autorización de presupuesto.

## 9. Referencias

- API-Football — [How to get started](https://www.api-football.com/news/post/how-to-get-started-with-api-football-the-complete-beginners-guide).
- API-Football — [How to get all data from a league](https://www.api-football.com/news/post/how-to-get-all-data-from-a-league-with-api-football).
- API-Football — [Injuries endpoint](https://www.api-football.com/news/post/new-endpoint-injuries).
- Auditoría complementaria: [player-data-schema-audit.md](player-data-schema-audit.md).


### Estado de la frontera API-Football (30 dic 2026)

El adaptador offline de lesiones conserva actualmente `team_api_id`, `player_api_id`, `fixture_api_id` cuando el payload lo proporciona, `league_api_id`, `season` y `query_date`, además de `status_raw` y `reason_raw` junto con el estado normalizado. La consulta y su contexto quedan identificados sin inferir la hora de publicación del proveedor. En `refresh_injuries()`, la resolución del equipo SOC usa `Team.api_id` exacto y con namespace de deporte; una fila con ID ausente/inválido o sin crosswalk detiene la actualización del snapshot y conserva las filas anteriores. `player_api_id` aún no se persiste: esa persistencia corresponde al historial append-only propuesto aquí, no a una ampliación improvisada de `InjuryRec`.


Validación del seguimiento de lesiones (30 dic 2026): los cambios de resolución exacta de equipo y persistencia segura del snapshot pasaron los workflows #1008 y #1009; la ampliación de provenance y retención de campos originales pasó el workflow #1016 (`52710045776`) en el commit de código/tests `30e5e44`. Migraciones PostgreSQL, validador del ledger y suite backend/ledger finalizaron en `success`. Los commits posteriores solo actualizaron documentación.


## 10. Diseño detallado de persistencia append-only de reportes de lesión (propuesta; no migración)

### 10.1 Separar extracción de observaciones de jugador

Una tabla de observaciones por jugador no puede representar por sí sola una respuesta vacía, un error o una cobertura parcial sin jugadores. Se proponen dos niveles independientes:

**A. `injury_report_fetches` — una fila por intento de consulta**

| Campo | Tipo conceptual | Regla |
|---|---|---|
| `id` | PK interna | Identifica una extracción concreta. |
| `sport`, `competition`, `season` | texto validado | Alcance exacto de la consulta; no inferir que varias ligas son una sola. |
| `provider`, `provider_league_id` | texto | Namespace y liga de la fuente. |
| `query_date` | date | Día solicitado al endpoint; no equivale a fecha de publicación. |
| `observed_at` | timestamptz | Momento de respuesta/captura en WolfEdge, asignado por el caller una sola vez. |
| `coverage_status` | enum | `complete`, `partial`, `empty_unknown`, `not_covered`, `provider_error`. |
| `result_count` | entero nullable | Número de filas recibidas solo si la respuesta se pudo interpretar. |
| `normalizer_version` | texto | Versión del adaptador/contrato. |
| `payload_hash` | texto nullable | Hash de respuesta normalizada; no guardar el payload íntegro sin validar licencia. |
| `error_code` | texto nullable | Código sanitizado; nunca credenciales ni cuerpo sensible. |

Una respuesta HTTP exitosa no demuestra cobertura completa. `complete` solo puede usarse cuando el contrato/documentación del endpoint y el resultado permitan demostrar el alcance consultado. Si no puede demostrarse, usar `partial` o `empty_unknown`. Los errores se registran en la extracción, no como lesión ni como disponibilidad de jugadores.

**B. `injury_report_observations` — cero o más filas por extracción**

| Campo | Tipo conceptual | Regla |
|---|---|---|
| `id` | PK interna | Inmutable. |
| `fetch_id` | FK `injury_report_fetches.id` | Extracción de origen. |
| `sport`, `provider` | texto validado | Repetidos para validar namespace y facilitar filtros. |
| `provider_player_id`, `provider_team_id` | texto | IDs exactos del payload, no nombres. |
| `player_id` | FK nullable | Solo si existe crosswalk `verified` válido en el momento observado. |
| `team_id` | FK nullable | Solo tras crosswalk exacto por deporte/proveedor; API-Football SOC ya valida `Team.api_id` en el snapshot legacy. |
| `provider_fixture_id` | texto nullable | ID de fixture de origen; no es `match_id`. |
| `match_id` | FK nullable | Solo tras validar fixture ID, liga y equipos recíprocos. |
| `status_raw`, `reason_raw` | texto nullable | Valores originales sin reinterpretar. |
| `status_normalized` | enum/texto | Clasificación versionada; `unknown` no significa sano. |
| `provider_published_at` | timestamptz nullable | Solo si la fuente publica ese tiempo de forma verificable. |
| `valid_until` | timestamptz nullable | Solo con semántica de vigencia respaldada por la fuente; no inventar TTL. |
| `observed_at` | timestamptz | Copiado de la extracción de origen, no de la fecha del fixture. |
| `normalizer_version` | texto | Versión que produjo el estado normalizado. |
| `payload_hash` | texto | Hash estable del registro normalizado/origen permitido. |



### 10.2 Reglas de integridad e idempotencia

- No borrar ni actualizar filas históricas. Correcciones se insertan como nueva observación asociada a una extracción posterior.
- La extracción es el registro de cobertura incluso si `result_count=0`; no se fabrican observaciones de jugador.
- Idempotencia de una misma respuesta: una clave candidata es `(fetch scope, provider_player_id, provider_team_id, provider_fixture_id, payload_hash, normalizer_version)`. El mismo hash repetido no debe crear duplicados; un hash diferente crea una nueva versión. La clave final debe incluir el `fetch_id` o un identificador estable de lote según la política elegida para conservar intentos sin duplicar observaciones.
- No asumir que dos respuestas con mismo jugador/fixture son iguales si cambia estado, motivo, equipo o payload hash.
- Los IDs de proveedor se almacenan como texto en el historial para preservar el namespace; el adaptador puede seguir validando enteros positivos al recibir API-Football.
- No hacer FK obligatoria a `players` ni a `matches`: ambos crosswalks pueden estar pendientes. Las columnas provider IDs siempre deben sobrevivir aunque el vínculo canónico no exista.
- Un crosswalk de jugador verificado debe ser único y no solaparse temporalmente dentro de `(sport, provider, provider_player_id)`. Un cambio de equipo no crea un jugador nuevo.
- No guardar el payload completo de API-Football hasta revisar licencia, retención y datos permitidos. Hash + campos normalizados bastan para la primera fase.
- La ausencia de un jugador en una respuesta posterior no equivale a alta médica ni a disponibilidad. La observación de cobertura se registra en `injury_report_fetches`.

### 10.3 Tiempo y consumo por el motor

- `observed_at` se fija al recibir la respuesta, usando reloj UTC timezone-aware. `query_date` describe el parámetro consultado, no cuándo se publicó cada lesión.
- El adaptador actual no devuelve `provider_published_at`; debe permanecer NULL. No convertir `query_date`, kickoff ni `observed_at` en hora de publicación.
- Para un feature cutoff `T`, una observación solo es elegible si `observed_at < T` y, cuando exista, `provider_published_at < T`; además debe superar el crosswalk y el gate de cobertura. `unknown`, `empty_unknown`, `partial` y `provider_error` nunca se convierten en `available`.
- La primera versión no alimenta `team_state()` ni `Data.players()`. Se mantiene aislada en almacenamiento y evaluación shadow hasta probar cobertura, identidad, frescura y utilidad incremental OOS.

### 10.4 Gates de aprobación antes de migrar

1. Aprobar formalmente los dos niveles (`fetches` + `observations`) y el enum de cobertura.
2. Confirmar licencia y retención de campos/hash para API-Football; no asumir que una respuesta vacía es exhaustiva.
3. Definir una política explícita de idempotencia que conserve intentos y correcciones sin duplicar filas.
4. Definir crosswalk de jugador verificado y reglas de vigencia; no crear jugadores por nombres de reporte.
5. Añadir tests sintéticos para respuesta vacía, error, parcial, duplicados, corrección, mismo jugador en equipos distintos, IDs no mapeados y corte temporal.
6. Solo después, proponer migración Alembic y probarla en PostgreSQL de CI. No activar captura live ni backfill sin presupuesto y aprobación separados.

**Estado:** diseño técnico para revisión. No se añadieron modelos, tablas, migraciones, workers ni escrituras en DB.


### 10.5 Matriz de cobertura y fallos

| Resultado de la consulta | Estado | ¿Puede crear observaciones de jugador? | Interpretación permitida |
|---|---|---|---|
| Error de red, proveedor o parseo sin respuesta fiable | `provider_error` | No | Se desconoce el contenido; nunca equivale a cero lesiones. |
| Proveedor indica explícitamente que liga/temporada/endpoint no está cubierto | `not_covered` | No | No hay cobertura de fuente para ese alcance. |
| Respuesta válida vacía, sin prueba de exhaustividad | `empty_unknown` | No | No se sabe si significa ausencia de reportes, falta de publicación o cobertura incompleta. |
| Respuesta con datos, pero alcance parcial o filas rechazadas | `partial` | Solo filas validadas, manteniendo el lote parcial | No inferir exhaustividad; consumidores deben aplicar abstención. |
| Respuesta válida y cobertura exhaustiva demostrada por contrato/metadata de fuente | `complete` | Sí, filas validadas | Solo cubre exactamente el scope registrado; no extiende a otras ligas/días. |

Reglas fail-closed:
- `complete` no es el valor por defecto y no se deriva de HTTP 200, `result_count > 0` ni de que todos los objetos recibidos sean parseables.
- Si el parser detecta identidad inválida o colisión que impide confiar en el lote, el lote no se proyecta como `complete`; se registra `provider_error` o `partial` según se sepa si hubo filas válidas parciales. No se elimina un snapshot legacy previo.
- En `provider_error` y `not_covered`, `result_count` es NULL salvo que la fuente haya devuelto un recuento verificable. En `empty_unknown`, `result_count=0`.
- Una respuesta con cero jugadores nunca crea filas sintéticas de disponibilidad.

### 10.6 Idempotencia y correcciones

La unidad de idempotencia de escritura es el **intento de extracción** (`fetch_id`):

- El caller crea o recupera una sola fila de extracción para la misma operación de escritura/reintento de DB. Los reintentos de persistencia reutilizan ese `fetch_id`.
- Dentro de un `fetch_id`, la clave candidata de observación es `(provider_player_id, provider_team_id, provider_fixture_id nullable, payload_hash, normalizer_version)`. La misma clave se inserta una sola vez.
- Una nueva extracción real, aunque devuelva exactamente el mismo estado, tiene otro `fetch_id` y `observed_at`; conserva evidencia de que la fuente fue consultada de nuevo. No se confunde con una corrección.
- Una corrección posterior tiene nuevo `fetch_id` y nuevo `payload_hash` (o nueva versión del normalizador si cambia la interpretación). Nunca se actualiza la fila anterior.
- Dos filas del mismo jugador/fixture con equipos distintos en un mismo lote se rechazan salvo que el contrato de la fuente documente el caso; no se resuelve el conflicto por nombre.
- Las constraints de DB deberán reflejar esta semántica con unique constraint por `fetch_id` + identidad provider + hash/version; los nullable del fixture requieren una estrategia explícita de NULLS NOT DISTINCT o clave normalizada para evitar duplicados en PostgreSQL. No fijar esa constraint hasta decidir la versión PostgreSQL soportada.

**Límite actual detectado:** `ApiFootballInjuries.fetch()` aplana todas las respuestas de liga/día en una sola lista. Cuando una consulta devuelve cero filas, la frontera `registry.call()` no conserva una entidad que permita saber qué liga/día se consultó ni distinguir vacío de consulta omitida. Para implementar el contrato se deberá cambiar la interfaz de captura de lesiones o añadir una ruta nueva que devuelva resultados por consulta (incluidos vacíos y errores) sin romper el adaptador legacy. No inferir el historial de cobertura a partir de la lista aplanada.


### 10.7 Interfaz de captura por consulta añadida en staging

Se añadió `ApiFootballInjuries.fetch_reports()` como interfaz paralela y no conectada al pipeline live. Devuelve una entrada por liga/día con `league_api_id`, `season`, `query_date`, `coverage_status`, `result_count`, `rows` y, solo en fallos, `error_code` sanitizado. No emite un campo `error` vacío en respuestas exitosas. Las respuestas vacías se marcan `empty_unknown`; respuestas con datos sin prueba de exhaustividad se marcan `partial`; `SourceError` se representa como `provider_error`. No establece `observed_at`: ese timestamp debe asignarlo el futuro caller de persistencia al recibir la respuesta. El método legacy `fetch()` no se ha cambiado y continúa devolviendo la lista plana consumida por el registry.


### 10.8 Envelope puro de extracción e idempotencia (staging)

Se añadió `backend/app/ingest/injury_envelopes.py`, una capa pura sin red, reloj del sistema ni escrituras DB. `build_injury_fetch_envelope(report, fetch_id, observed_at, provider, normalizer_version)` valida el scope y devuelve un envelope serializable:

- El caller debe crear `fetch_id` y `observed_at` una sola vez por intento de extracción. Un retry de persistencia reutiliza ambos valores y obtiene el mismo envelope.
- Una nueva consulta real recibe otro `fetch_id` y otro `observed_at`, aunque la respuesta sea idéntica. El `payload_hash` permanece igual cuando el contenido normalizado es igual.
- Una corrección posterior recibe un nuevo fetch ID y produce nuevo hash; no muta la extracción previa.
- `observed_at` debe ser timezone-aware y se normaliza a UTC. No se lee el reloj desde el helper.
- Los IDs provider player/team deben ser positivos; fixture ID puede ser NULL y se conserva como NULL.
- Una identidad repetida jugador/equipo/fixture con payload idéntico se colapsa en una sola observación. Si la misma identidad trae payload contradictorio, el lote se rechaza. Un jugador asociado a dos equipos en un mismo fetch también se rechaza.
- El envelope conserva el `result_count` del proveedor aunque observaciones idénticas duplicadas se colapsen. La diferencia permite auditar filas de origen frente a observaciones normalizadas únicas.
- Respuestas `empty_unknown`, `provider_error` y `not_covered` conservan el scope y no fabrican observaciones. Los errores/no cobertura requieren recuento NULL y lista vacía.
- El helper no decide ni eleva `coverage_status`: conserva el estado explícito entregado por el adaptador. En particular, no promueve `partial` a `complete`. Si el caller declara `complete`, debe aportar `coverage_evidence_ref` no vacío que identifique la evidencia contractual/metadata de exhaustividad; esa referencia forma parte del hash y del envelope. Un `complete` sin evidencia se rechaza. Los estados no reconocidos también se rechazan limpiamente.

Tests offline en `backend/tests/test_injury_envelopes.py` cubren retry con el mismo fetch ID, nueva extracción con respuesta igual, corrección append-only, duplicados idénticos/contradictorios, jugador en dos equipos, fixture ID NULL, scopes vacíos/error/no cubiertos y validación de timestamps/IDs.

**Límite deliberado:** todavía no hay repositorio de persistencia, constraint SQL ni migración. La unidad de idempotencia del storage futuro seguirá siendo `fetch_id`; el helper solo produce un envelope determinista para que esa capa pueda implementarse y probarse antes de conectar una DB.


### 10.9 Escritor transaccional aislado (staging, sin tablas ni migración)

Se añadió `backend/app/ingest/injury_persistence.py` como adaptador de escritura genérico que recibe las clases ORM de fetch y observation desde el caller. No define modelos, no altera `InjuryRec`, no registra workers ni se conecta al pipeline live.

- Inserta el encabezado de extracción y todas sus observaciones dentro de un savepoint SQLAlchemy. Si falla cualquier observación, el savepoint revierte también el encabezado y las filas hijas; no deja una extracción parcial.
- No ejecuta `commit()`: el caller conserva el control de la transacción exterior y puede confirmar o revertir el lote completo.
- La repetición del mismo `fetch_id` es idempotente solo si coinciden el encabezado inmutable, `observed_at` normalizado a UTC y el conjunto completo de observaciones. Si el mismo ID llega con contenido distinto o faltan/sobran observaciones persistidas, falla con `ValueError`; no actualiza ni borra filas.
- Un nuevo fetch ID añade una nueva extracción, aunque el hash del payload sea igual.
- Compara valores NULL de fixture y timestamps UTC de forma determinista, incluyendo el round-trip timezone-naive de SQLite usado por tests.
- Tests offline en `backend/tests/test_injury_persistence.py` cubren inserción, retry, conflicto de retry, nueva extracción, rollback exterior, rollback atómico ante constraint failure y scopes vacíos/error/no cubiertos.

**Límite deliberado:** el writer requiere que los futuros modelos aporten unicidad DB para `fetch_id` y las claves de observación, además de la FK/índice correspondiente. El chequeo de aplicación detecta retries conflictivos, pero no sustituye constraints únicas frente a dos transacciones concurrentes. Esas constraints y la estrategia PostgreSQL para fixture NULL deben diseñarse junto con la migración, que permanece bloqueada. El writer no está llamado desde ningún proceso ni usa datos de proveedor.


### 10.10 Sanitización de errores de extracción

La ruta fetch_reports() no debe propagar mensajes de excepción ni fragmentos de cuerpos HTTP al historial. Para provider_error conserva únicamente error_code con formato ASCII controlado (por ejemplo, HTTP_429, HTTP_500 o SOURCE_ERROR). El envelope valida el formato y el writer persiste el código nullable en el encabezado de extracción. El mensaje bruto del proveedor no se almacena en el contrato de lesiones. Los tests offline comprueban que el texto de error sintético no se filtra y que códigos con texto arbitrario se rechazan.



### 10.11 Semántica SQL de unicidad y reintentos concurrentes (decisión de diseño)

La unicidad de observaciones con `provider_fixture_id` nullable no debe depender de una constraint compuesta ordinaria: en PostgreSQL, dos valores NULL se consideran distintos para una restricción UNIQUE tradicional y podrían admitir duplicados lógicos. Para mantener compatibilidad sin depender de `NULLS NOT DISTINCT`, la migración futura debe crear dos índices únicos parciales:

- Para fixture conocido: `(fetch_id, provider_player_id, provider_team_id, provider_fixture_id)` con predicado `provider_fixture_id IS NOT NULL`.
- Para fixture desconocido: `(fetch_id, provider_player_id, provider_team_id)` con predicado `provider_fixture_id IS NULL`.

`payload_hash` es un atributo de integridad/contenido, **no** parte de la identidad única: incluirlo en el índice permitiría dos filas para el mismo jugador/equipo/fixture dentro de un fetch si el contenido difiriera. La DB debe rechazar esa segunda fila aunque la validación del envelope ya detecte duplicados contradictorios. El `fetch_id` vincula cada observación a un único encabezado, cuyo `provider` y `normalizer_version` forman parte del scope inmutable. No se debe sustituir NULL por una cadena centinela: podría colisionar con un valor real o esconder la ausencia de identidad de fixture.

La unicidad de `injury_report_fetches.fetch_id` también debe imponerse en DB. Si dos transacciones intentan insertar simultáneamente el mismo `fetch_id`, la constraint única es la autoridad final: una inserción puede ganar y la otra debe recibir conflicto de unicidad. El writer actual usa un savepoint y no hace commit; no debe interpretar ese conflicto como éxito ni ocultarlo. Se añadió `persist_injury_fetch_envelope_with_retry(session_factory, ...)` como coordinador aislado: abre una sesión/transacción nueva para cada intento; si el writer recibe `IntegrityError`, deja cerrar y revertir esa sesión, abre otra transacción y busca el `fetch_id`. Si el encabezado no existe, vuelve a lanzar el error original (no oculta fallos de constraints ajenos). Si existe, delega la comparación exacta del encabezado y del conjunto completo de observaciones al writer: solo una coincidencia devuelve `already_persisted`; una discrepancia falla como conflicto. La segunda lectura ocurre en una transacción nueva y no depende de un snapshot `REPEATABLE READ` anterior.

La prueba SQLite actual demuestra el round-trip de NULL y la comparación de retries en la capa de aplicación, pero **no demuestra** que PostgreSQL rechace duplicados NULL bajo la constraint compuesta ordinaria usada por el modelo ORM de prueba. Se añadió `backend/tests/test_injury_postgres_constraints.py`: usa tablas aisladas de prueba y reproduce ambos índices parciales, verifica duplicados con fixture NULL y conocido incluso cuando cambia el payload_hash, permite identidades de fixture realmente distintas y prueba carreras concurrentes para ambos casos. Esto valida la semántica PostgreSQL del diseño, pero **no valida todavía un modelo ni una migración de producción**, porque esos objetos aún no existen. La migración seguirá bloqueada hasta que el diseño se traslade a los modelos reales, se pruebe la política de retry del caller y se confirme la versión PostgreSQL objetivo.


### 10.12 Frontera con el snapshot legacy y almacenamiento operativo

La auditoría de `staging/p0-security` confirma que el pipeline actual sigue consumiendo `registry.call("injuries")` y reemplaza el conjunto de filas `InjuryRec` por deporte después de validar las filas recibidas. `InjuryRec` no conserva historial append-only: es un snapshot reemplazable usado por el motor legacy, que además aplica su propia ventana temporal antes del kickoff.

La nueva ruta `ApiFootballInjuries.fetch_reports()` es aditiva y no está registrada como consumidor del pipeline legacy. Conserva una entrada por liga/día, incluidos vacíos y errores, pero todavía no asigna `fetch_id` ni `observed_at`, no crea envelopes automáticamente y no escribe en base de datos. El helper de envelopes y el writer transaccional también permanecen desconectados.

Esta separación debe mantenerse hasta que exista una migración revisada, constraints de unicidad probadas en PostgreSQL, política de retry concurrente y tests de integración. No se debe convertir `InjuryRec` en historial ni hacer que el motor legacy lea directamente las tablas append-only como parte de esa migración.

Regla de almacenamiento del proyecto:
- GitHub conserva código, contratos, migraciones, tests y documentación versionada.
- PostgreSQL conserva registros operativos consultables y relacionales: extracciones, observaciones, identidad, predicciones, resultados y auditoría temporal.
- Datasets voluminosos y artefactos derivados se guardan fuera del repositorio Git, en almacenamiento de objetos versionado por hashes/referencias cuando el volumen lo justifique.
- Los datos se adquieren progresivamente por demanda; no se realizan backfills ni consultas de proveedor sin autorización y presupuesto explícitos.
