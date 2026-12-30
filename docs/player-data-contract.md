# WolfEdge — contrato de datos individuales (diseño, no migración)

**Fecha:** 30 de diciembre de 2026  
**Rama objetivo:** `staging/p0-security`  
**Estado:** contrato parcialmente implementado en staging. Los modelos ORM y la migración 0020 crean el almacenamiento de extracciones/observaciones; captura y persistencia siguen desconectadas del pipeline operativo. Licencia y retención continúan pendientes de aprobación.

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

### 10.4 Gates antes de adquisición operativa

Los gates de diseño y persistencia ya implementados en staging no autorizan captura real. Antes de conectar un caller/worker se requiere:

1. Confirmación de licencia y retención de los campos normalizados y hashes que se conservarán.
2. Política aprobada de retención, acceso, auditoría y eliminación excepcional compatible con el append-only.
3. Política de presupuesto, límites, frecuencia y scopes por proveedor; autorización expresa antes de cualquier consulta con coste.
4. Crosswalk de jugador verificado y reglas de vigencia; no crear jugadores por nombres de reportes.
5. Pruebas de identidad, cobertura, temporalidad, fallos, rollback, retry y protección append-only sobre PostgreSQL.
6. Aprobación separada para conectar adquisición; no modificar el pipeline legacy ni activar consumo del motor.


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

### 10.6 Idempotencia y correcciones (implementado en staging)

La unidad de idempotencia de escritura es el intento de extracción (`fetch_id`):

- El caller crea un ID único por consulta real. Un retry de escritura reutiliza ese ID y el mismo `observed_at`.
- Un nuevo intento real recibe nuevo `fetch_id` y timestamp, aunque la respuesta sea idéntica.
- Una corrección posterior se inserta como nueva extracción; no se modifica el historial anterior.
- Dentro de un fetch, la identidad de observación es jugador/equipo/fixture del proveedor. Los índices únicos parciales separan fixture conocido y NULL; `payload_hash` no forma parte de la clave.
- El writer compara encabezado y conjunto íntegro de observaciones. Un retry exacto devuelve `already_persisted`; diferencias se rechazan.
- El coordinador abre una transacción nueva para resolver conflictos concurrentes y no oculta errores de integridad ajenos.


### 10.7 Interfaz de captura por consulta añadida en staging

Se añadió `ApiFootballInjuries.fetch_reports()` como interfaz paralela y no conectada al pipeline live. Devuelve una entrada por liga/día con `league_api_id`, `season`, `query_date`, `coverage_status`, `result_count`, `rows` y, solo en fallos, `error_code` sanitizado. No emite un campo `error` vacío en respuestas exitosas. Las respuestas vacías se marcan `empty_unknown`; respuestas con datos sin prueba de exhaustividad se marcan `partial`; `SourceError` se representa como `provider_error`. No establece `observed_at`: ese timestamp debe asignarlo el futuro caller de persistencia al recibir la respuesta. El método legacy `fetch()` no se ha cambiado y continúa devolviendo la lista plana consumida por el registry.


### 10.8 Envelope puro de extracción e idempotencia (implementado en staging)

`backend/app/ingest/injury_envelopes.py` no hace red, no lee reloj y no escribe DB. `build_injury_fetch_envelope()` valida scope, timestamp UTC, IDs positivos, estado de cobertura, recuento, errores sanitizados y observaciones; devuelve hash determinista.

El caller aporta `fetch_id`, `observed_at`, proveedor y versión del normalizador. Los retries reutilizan ambos identificadores; una nueva consulta obtiene un ID nuevo. Duplicados idénticos se colapsan, contradicciones por identidad y jugadores asignados a dos equipos en el mismo fetch se rechazan. El envelope nunca promueve cobertura parcial a completa; `complete` exige referencia de evidencia explícita.

Tests offline cubren retries, nueva extracción igual, correcciones append-only, duplicados, fixture NULL, errores, scopes vacíos y temporalidad.


### 10.9 Escritor transaccional y modelos ORM (implementados en staging)

`backend/app/ingest/injury_persistence.py` inserta encabezado y observaciones dentro de savepoint, no hace commit y deja la transacción exterior al caller. Si una fila hija falla, el savepoint revierte el encabezado y todas las filas hijas.

La migración Alembic `0020` crea `injury_report_fetches` y `injury_report_observations`; los modelos ORM reales reflejan campos, FK restrictiva, checks e índices únicos parciales. El coordinador `persist_injury_fetch_envelope_with_retry()` reintenta desde una sesión/transacción nueva y solo acepta un conflicto si el encabezado y todas las observaciones coinciden exactamente.

Pruebas existentes cubren persistencia con modelos reales SQLite, retry idempotente, estado normalizado inválido, identidad fixture NULL duplicada, rollback ante error y recuentos nulos inválidos. Las pruebas PostgreSQL cubren concurrencia e índices únicos; la prueba adicional de triggers se ejecuta después de migración 0020.


### 10.10 Sanitización de errores de extracción (implementada en staging)

La ruta `fetch_reports()` no propaga mensajes de excepción ni cuerpos HTTP al historial. Para `provider_error` conserva únicamente `error_code` ASCII controlado (por ejemplo `HTTP_429`, `HTTP_500` o `SOURCE_ERROR`). El envelope valida el formato y el modelo SQL exige código solo para ese estado. No se almacena el mensaje bruto del proveedor.


### 10.11 Unicidad SQL y reintentos concurrentes (implementado en staging)

La unicidad de observaciones con `provider_fixture_id` nullable se implementa mediante dos índices únicos parciales, compatibles con PostgreSQL sin depender de `NULLS NOT DISTINCT`:

- Fixture conocido: `(fetch_id, provider_player_id, provider_team_id, provider_fixture_id)` cuando `provider_fixture_id IS NOT NULL`.
- Fixture desconocido: `(fetch_id, provider_player_id, provider_team_id)` cuando `provider_fixture_id IS NULL`.

`payload_hash` es integridad/contenido, no parte de la identidad única. El encabezado `fetch_id` es PK. El writer compara el encabezado inmutable, `observed_at` y el conjunto completo de observaciones; un retry idéntico devuelve `already_persisted`, una discrepancia falla. El coordinador resuelve la carrera de inserción releyendo en una transacción nueva y solo reconoce el conflicto como retry si el encabezado existe y todo el contenido coincide. Los tests PostgreSQL ejercitan carreras de índices y `fetch_id`; los tests ORM SQLite ejercitan los modelos reales, retry y constraints.

La migración `0020` y los modelos ORM crean `injury_report_fetches` e `injury_report_observations`. La CI del commit `28d14cc` aplicó la migración y pasó el conjunto backend/PostgreSQL. El commit `02a407a` añadió `IS NOT NULL` explícito a las ramas `partial` y `empty_unknown` de la constraint de recuento, junto con pruebas negativas para ambos estados.

### 10.12 Frontera legacy, almacenamiento y retención

El pipeline actual sigue consumiendo `registry.call("injuries")` y reemplazando el snapshot `InjuryRec`. Ese modelo no es historial append-only. La ruta `fetch_reports()`, el builder de envelopes y el writer permanecen desconectados. No se debe convertir `InjuryRec` en historial ni hacer que el motor legacy lea directamente las tablas nuevas.

Distribución prevista:
- GitHub: código, contratos, migraciones, pruebas y documentación versionada.
- PostgreSQL: registros relacionales operativos, extracciones, observaciones, identidad, predicciones, resultados y auditoría temporal.
- Almacenamiento de objetos externo: datasets y artefactos voluminosos cuando el tamaño lo justifique, referenciados por hash/versionado.

**No existe todavía una política aprobada de retención ni una confirmación de licencia para conservar estos campos a largo plazo.** No se fija un TTL arbitrario ni se habilita purga automática. Antes de adquisición operativa se debe decidir qué campos pueden persistirse, durante cuánto tiempo, cómo se atienden solicitudes de borrado/retención contractual y cómo se audita cualquier eliminación autorizada. Los triggers append-only impiden UPDATE/DELETE ordinarios; cualquier futura política de retención deberá diseñar un procedimiento explícito, controlado y auditable, no desactivar silenciosamente la inmutabilidad.

No se realizan backfills ni consultas de proveedor sin presupuesto y autorización expresos.

### 10.13 Inmutabilidad a nivel de base de datos (implementada en migración 0020)

La migración 0020 crea triggers para rechazar `UPDATE` y `DELETE` en ambas tablas. En PostgreSQL, ambos triggers comparten una función PL/pgSQL que aborta la mutación; SQLite recibe triggers equivalentes con `RAISE(ABORT)`. La migración falla de forma cerrada en dialectos no contemplados. Esto protege también frente a escrituras SQL ajenas al writer Python.

La inmutabilidad aplica tanto al encabezado de extracción como a las observaciones. Las correcciones y nuevas respuestas se representan mediante un nuevo `fetch_id` y nuevas filas. La FK `ON DELETE RESTRICT` por sí sola no protegía el encabezado contra cambios ni las observaciones contra UPDATE; los triggers cierran ese hueco. La función/triggers se eliminan en downgrade antes de retirar las tablas. La prueba de integración PostgreSQL debe verificar UPDATE/DELETE de ambos tipos de fila después de aplicar migración 0020.



### 10.14 Caller offline para informes ya capturados (implementado en staging)

`backend/app/ingest/injury_capture.py` orquesta el paso entre un informe ya adquirido y el envelope append-only. Recibe el mapping del informe como argumento; no instancia proveedores, no hace HTTP, no programa tareas ni activa el pipeline legacy. Asigna `fetch_id` (UUID) y `observed_at` UTC una sola vez, construye el envelope determinista y llama al coordinador transaccional con retry.

Para reintentar la misma respuesta capturada, el caller debe reutilizar el mismo `fetch_id` y `observed_at`. Una nueva adquisición debe invocar el caller con identidad nueva, incluso si el contenido es idéntico. Un reloj inyectable permite probar que el timestamp se obtiene una sola vez. El caller no muta el informe ni hace commit fuera del coordinador.

Las pruebas usan los modelos ORM reales sobre SQLite y cubren persistencia/retry exacto, nueva extracción idéntica con nuevo ID, timestamp asignado una sola vez y rechazo de timestamps no conscientes de zona horaria. Esta pieza sigue desconectada de `ApiFootballInjuries.fetch_reports()`, registry, scheduler y motor; no realiza llamadas ni consume presupuesto de proveedor.


### 10.15 Procesamiento offline de lotes capturados (implementado en staging)

`persist_captured_injury_reports()` acepta exclusivamente una lista ya capturada; no llama a `fetch_reports()` ni a ningún proveedor. Valida la forma y unicidad del scope completo (deporte, liga del proveedor, temporada y fecha) antes de escribir la primera fila. Después persiste cada scope en su propia transacción, con un `fetch_id` y timestamp independientes. Un fallo de una liga/día no revierte las extracciones ya confirmadas de otros scopes; el resultado conserva el orden de entrada.

Esta semántica evita tanto duplicar un mismo scope accidentalmente dentro del lote como crear una transacción global larga. No implica atomicidad de lote: cada extracción es una unidad independiente y un fallo posterior no revierte las anteriores. Para que un retry de aplicación también sea idempotente, el caller debe generar y conservar de forma duradera el par `fetch_id`/`observed_at` de cada scope **antes de iniciar el lote**, y pasarlos en el mismo orden mediante `capture_metadata`. También puede reutilizar los pares devueltos por un lote que terminó completamente. La función valida toda esa metadata antes de escribir y reutiliza exactamente las identidades originales. Si se omite metadata y una ejecución falla a mitad, las transacciones previas permanecen confirmadas, pero la excepción no devuelve los IDs generados internamente; por eso no debe usarse ese modo cuando se necesita recuperación tras interrupciones. Una nueva adquisición no debe reutilizar identidades anteriores. Los tests offline cubren scopes distintos, rechazo pre-write de scopes duplicados y metadata inválida, retry completo sin duplicados, lote vacío, fallo de un envelope posterior que conserva el commit anterior y recuperación tras interrupción usando metadata preasignada. La adquisición real, el registry y el scheduler permanecen desconectados.


### 10.16 Frontera con el snapshot legacy y el impacto de jugadores

La captura append-only de las secciones 10.14–10.15 **no sustituye** el flujo legacy de lesiones ni se consume todavía en predicciones. El registry actual sigue invocando el contrato legacy `fetch()`; `refresh_injuries()` actualiza la tabla reemplazable `InjuryRec`, y el cálculo de contexto de jugadores consulta ese snapshot por equipo dentro de la ventana previa al kickoff. El método `fetch_reports()` y el caller de persistencia append-only son interfaces separadas y no están conectados al registry, scheduler, `InjuryRec`, motores SOC/NBA, shadow collection ni Top 5.

Por tanto, las observaciones append-only **no deben interpretarse como features activas**, ni sus registros como evidencia de que el motor ya usa un historial de lesiones. Tampoco se debe convertir el historial en un snapshot de consumo mediante una lectura directa sin resolver primero identidad canónica jugador/equipo/fixture, cobertura, frescura, temporalidad, conflictos y ausencia de informes. La integración futura deberá definir explícitamente la proyección temporal que corresponde a cada kickoff, evitar doble contabilización con el snapshot legacy y probar que ningún dato observado después del cutoff llega al motor. Hasta superar esos gates, el almacenamiento es una frontera de captura/auditoría aislada, no una mejora predictiva ni una fuente de picks.


### 10.17 Proyección temporal offline de contexto de lesiones (aislada)

Se añadió `backend/app/engine/player_context_projection.py` como contrato puro para proyectar evidencia de lesiones ya capturada sobre un fixture concreto. No realiza I/O, no resuelve nombres, no consulta tablas, no adquiere datos y no está conectado a `Data.players()`, `WaltersCore`, registry, scheduler, shadow collection, Top 5 ni predicciones live.

La función exige:
- identidad explícita del fixture: deporte, Match ID, equipos canónicos distintos, kickoff y mapa exacto de IDs de fixture por proveedor;
- cutoff timezone-aware estrictamente anterior al kickoff;
- extracción observada estrictamente antes del cutoff;
- fixture de proveedor exacto y crosswalks explícitos de jugador/equipo con estado `verified`;
- equipo canónico perteneciente a uno de los dos equipos del fixture;
- estado normalizado dentro del vocabulario permitido;
- si la fuente proporciona `provider_published_at`, también debe ser anterior al cutoff.

Reglas de interpretación:
- `complete` describe el alcance de la consulta al proveedor, no garantiza que se hayan publicado informes médicos de todos los jugadores. La ausencia de una fila **nunca significa que el jugador esté sano o disponible**.
- `empty_unknown`, `not_covered` y `provider_error` no crean observaciones ni disponibilidad sintética.
- `partial` puede conservar observaciones individualmente verificadas, pero la proyección queda `provisional`.
- Identidad sin verificar, fixture no mapeado, equipo ajeno y observaciones fuera del cutoff se excluyen y dejan motivo auditable.
- Dos estados distintos para el mismo jugador/equipo canónico generan `conflict`; no se sobrescribe silenciosamente una observación con otra. Observaciones repetidas con el mismo estado conservan la más reciente que siga siendo pre-cutoff.
- Un resultado sin observaciones queda `unknown`; no se completa con una lista de jugadores sanos.

Los tests offline cubren identidad, fixture y equipo, cutoff exacto/post-cutoff, publicación posterior, cobertura parcial/vacía/error, ausencia desconocida, conflictos y duplicados del mismo estado. Este contrato es solo una primera proyección de lesiones; no resuelve todavía el crosswalk persistente de jugador ni el diseño de proyección de alineaciones/minutos. No se han añadido migraciones, llamadas a proveedores, backfills ni cambios al motor actual.


### 10.18 Resolución bitemporal de identidad canónica de jugador (offline)

Se añadió `backend/app/engine/player_identity.py` con un resolvedor puro de crosswalks explícitos. No consulta base de datos, no llama a proveedores, no realiza fuzzy matching por nombre y no crea ni modifica mappings.

Cada fila de crosswalk suministrada debe declarar:
- proveedor y deporte;
- ID de jugador del proveedor;
- ID canónico interno;
- intervalo de validez en el dominio de origen `[valid_from, valid_to)`, con `valid_to` opcional;
- `recorded_at`, instante desde el que WolfEdge conocía ese mapping.

La resolución recibe dos tiempos distintos:
- `identity_valid_at`: instante del dominio para el que se necesita la identidad (por ejemplo, la observación);
- `known_at`: cutoff de conocimiento de WolfEdge. Solo se consideran mappings registrados estrictamente antes de ese instante.

El resultado es `verified` solo si existe exactamente una fila válida en ambos tiempos. Sin filas devuelve `unresolved`; más de una fila coincidente devuelve `conflict`, incluso si ambas apuntan al mismo ID canónico. No se selecciona por orden ni se intenta resolver por nombre. Los intervalos inválidos y timestamps sin zona horaria se rechazan.

Los tests cubren proveedor/deporte, mapping futuro, intervalos históricos, duplicados solapados, conflicto entre IDs, falta de mapping y temporalidad. El contrato todavía no persiste crosswalks: antes de añadir tablas/migraciones habrá que aprobar el esquema, la procedencia, el proceso de revisión de mappings, la resolución de transferencias y las reglas para IDs reciclados por proveedor. Hasta entonces, la proyección de lesiones solo acepta mappings canónicos explícitos ya verificados.


### 10.19 Proyección canónica de observaciones de jugador por encuentro (offline)

Se añadió `backend/app/engine/canonical_player_fixture_context.py` para componer, en una sola frontera pura, la identidad bitemporal de jugador, identidad bitemporal de equipo y afiliación histórica jugador-equipo. No accede a SQL/ORM, no carga crosswalks, no llama a proveedores y no escribe datos.

Cada observación debe aportar proveedor, deporte, fixture ID, player ID, team ID, hora de observación, tipo de observación (`injury`, `lineup` o `player_stats`) y cobertura (`complete` o `partial`). La proyección:

- exige coincidencia exacta del provider fixture ID con el fixture canónico;
- excluye observaciones y publicaciones en o después del cutoff;
- resuelve jugador y equipo en el kickoff, con mappings conocidos estrictamente antes del cutoff;
- exige que la afiliación canónica del jugador en el kickoff coincida con el equipo del proveedor;
- exige que el equipo sea uno de los dos participantes del fixture;
- conserva referencias de procedencia y no convierte nombres, dorsales ni heurísticas en identidad;
- mantiene identidades ausentes como unresolved, conflictos como conflict y observaciones de varios proveedores como provisional para revisión/deduplicación.

La salida solo canonicaliza y referencia observaciones; no interpreta todavía el contenido médico, titularidad, minutos ni estadísticas, ni agrega una variable predictiva. `complete` describe la cobertura declarada por la consulta, no una garantía de completitud de la población de jugadores. La ausencia no significa jugador sano, disponible o no convocado.

Los tests offline cubren identidad y fixture exactos, afiliación, traspasos/discordancias, conflictos, multi-proveedor, cobertura parcial y temporalidad. El módulo permanece desconectado de `Data.players()`, `WaltersCore`, los motores SOC/NBA, scheduler, shadow collection, Top 5 y live. No se añade persistencia ni migración en esta etapa.


La proyección conserva un conjunto pequeño de hechos normalizados, no el payload bruto del proveedor: para lesiones, `status_normalized` con vocabulario cerrado (`out`, `questionable`, `doubtful`, `probable`, `unknown`); para alineaciones, `is_starter` booleano/null; y para alineaciones/estadísticas, `minutes_played` entero no negativo/null. Valores no tipados o fuera del vocabulario se rechazan. Estos campos son evidencia descriptiva, no coeficientes ni features productivas.


Si dos proveedores aportan la misma clase de observación para el mismo jugador, la proyección conserva ambas referencias como `duplicate_cross_provider` provisional para revisión; no suma minutos ni duplica al jugador. Si discrepan en el estado normalizado de lesión o en el indicador de titularidad, el resultado pasa a `conflict` y conserva ambas evidencias. Las diferencias de minutos entre capturas se mantienen como duplicidad provisional, no se promedian ni se fusionan automáticamente.


### 10.20 Agregación no aditiva de evidencia por jugador (offline)

Se añadió `backend/app/engine/player_context_fusion.py` para agrupar la proyección canónica por `canonical_player_id`, manteniendo una sola entrada de jugador y separando evidencia de lesiones, alineaciones y estadísticas/minutos. No genera ratings, probabilidades, features ni recomendaciones.

Reglas:
- cada jugador aparece una sola vez por fixture;
- cada dominio conserva sus registros de evidencia y referencias de proveedor;
- minutos de proveedores/capturas distintas nunca se suman ni promedian;
- duplicados multi-proveedor quedan en una colección de revisión separada;
- conflictos de identidad/equipo o de hechos se conservan y elevan el estado a `conflict`;
- una proyección vacía permanece `unknown`, nunca disponible/sana;
- la función no muta la entrada.

Este contrato reduce el riesgo de doble conteo, pero no decide aún qué observación es la mejor fuente para una feature productiva. La selección de fuente, la ventana de minutos, la semántica de titularidad, la relevancia de cada estado de lesión y el valor predictivo incremental requieren evaluación OOS por deporte/competición. El módulo permanece desconectado de los motores, scheduler, shadow collection, Top 5 y live.


### 10.21 Adaptador de normalizadores de proveedor a observaciones canónicas

Se añadió `backend/app/engine/player_observation_adapter.py` para convertir las salidas puras de `normalize_fixture_players` y `normalize_fixture_lineups` en filas tipadas consumibles por `project_canonical_player_observations`. El caller debe proporcionar proveedor, deporte, provider fixture ID y `observed_at` capturado como timestamp timezone-aware. No se lee el reloj ni se consulta el proveedor.

- Solo acepta cobertura verificada: `both_teams_present` para estadísticas de jugadores y `confirmed` para alineaciones; cobertura parcial permanece partial y `unverified` se rechaza.
- Contrasta exactamente el fixture ID normalizado con el ID externo suministrado.
- Mantiene los IDs externos de jugador/equipo sin convertirlos a canónicos; la resolución bitemporal posterior es obligatoria.
- En alineaciones, mapea role starter/substitute a un booleano explícito y no inventa minutos.
- En estadísticas, preserva minutos nulos y no deduce titularidad desde el flag `substitute`.
- No almacena payloads, no hace I/O y no activa features.

Los tests usan las salidas reales de los normalizadores offline para verificar cobertura, identidad del fixture, procedencia y valores nulos. Esta conexión de contratos reduce el trabajo futuro de integración, pero todavía no conecta la adquisición real ni el motor.


El mismo adaptador también incluye `build_injury_observations_from_envelope`, que traduce los envelopes append-only de lesiones al contrato canónico. Conserva `fetch_id`, proveedor, deporte, `observed_at`, fixture/player/team IDs y estado normalizado. Las coberturas sin datos (`empty_unknown`, `not_covered`, `provider_error`) producen cero observaciones y nunca una lista de jugadores sanos. Una lesión sin provider fixture ID se rechaza para esta proyección por encuentro: no se adivina a qué partido pertenece. El envelope actual no aporta una hora de publicación médica independiente, así que el adaptador no inventa `provider_published_at`; la proyección se limita a la hora observada y al cutoff de conocimiento.


### 10.22 Prueba integrada offline del recorrido de contexto de jugador

Se añadió `backend/tests/test_player_context_pipeline.py` como prueba de contrato extremo a extremo sin red ni base de datos: normalizadores de jugadores → adaptador de estadísticas → adaptador de envelope de lesiones → crosswalk bitemporal de jugador/equipo → afiliación histórica → proyección canónica por fixture → agregación no aditiva por jugador.

La prueba verifica que dos jugadores de equipos distintos quedan asociados correctamente al encuentro, que el mismo jugador puede conservar por separado su evidencia de lesión y minutos, y que no se duplica el registro canónico de jugador. No prueba adquisición real, persistencia de crosswalks ni valor predictivo; esos gates siguen pendientes.


### 10.23 Historial de minutos del jugador con corte temporal estricto (offline)

Se añadió `backend/app/engine/player_minutes_history.py` para proyectar minutos de participaciones históricas de cada jugador hacia un encuentro objetivo. Solo acepta partidos finalizados anteriores al kickoff objetivo y observaciones capturadas estrictamente antes del feature cutoff. Excluye explícitamente el encuentro objetivo, partidos futuros, encuentros no finalizados, identidades no verificadas y capturas posteriores al cutoff.

La ventana por defecto son las últimas cinco apariciones, configurable entre 1 y 20. El módulo calcula total y media únicamente cuando todas las apariciones seleccionadas tienen minutos inequívocos; un valor ausente no se convierte en cero. Repeticiones del mismo proveedor conservan la captura más reciente si los valores coinciden. Duplicados entre proveedores se conservan para revisión y no se suman; desacuerdos de minutos o fechas producen conflicto.

Este resumen es descriptivo y no es una feature predictiva validada. Antes de utilizarlo en SOC/NBA hay que confirmar semántica de minutos, cobertura de partidos, transferencias, ventanas apropiadas por deporte y valor incremental OOS. El módulo no adquiere datos, no consulta DB y no está conectado a motores ni live.


El agregador también expone `attach_player_minutes_history`, que une el historial al contexto actual solo por `canonical_player_id` exacto y el mismo `match_id`. No incorpora al roster jugadores que solo aparezcan en el historial; si no hay historia, conserva `null`. Conflictos/provisionalidad del historial se mantienen como estado separado y no se corrigen mediante promedios ni valores por defecto. Esto deja separadas la evidencia actual de lesión/alineación y la carga histórica de minutos.


También exige que una estadística de un partido marcado como final no tenga un `observed_at` anterior al timestamp de ese encuentro. Esta comprobación temporal evita aceptar como historial final una captura imposible anterior al propio partido.


La prueba integrada de pipeline también verifica el recorrido de minutos históricos: una aparición final previa y observada antes del cutoff se une al jugador del roster por ID canónico exacto, mientras el jugador sin historial permanece sin imputación. La evidencia de minutos del encuentro actual y la carga histórica permanecen en campos separados.


El estado de historial adjunto se calcula solo sobre los jugadores presentes en el roster actual; un conflicto histórico de un jugador ajeno al fixture no degrada el contexto de los participantes.


### 10.24 Correcciones append-only de crosswalks y diseño de persistencia

Los resolvers de identidad de jugador, identidad de equipo y afiliación jugador-equipo admiten eventos de corrección/revocación sin mutar filas anteriores. Las correcciones deben referenciar un evento existente del mismo scope y registrado antes que la corrección; las revocaciones requieren objetivo explícito. Una referencia inexistente, cruzada entre proveedores/deportes/jugadores o cronológicamente imposible falla cerrada. Los eventos posteriores al `known_at` no alteran la reconstrucción histórica anterior.

Se añadieron pruebas para comprobar que un evento de otro proveedor o de otro jugador no puede ser retirado desde un scope distinto. La resolución sigue siendo pura/offline; no se ha añadido estado de revisión ni persistencia a los resolvers.

El diseño propuesto para almacenamiento, aprobación, procedencia, constraints, retención y migración está en `docs/player-identity-persistence-design.md`. Es un diseño pendiente de revisión, no una autorización para crear tablas, ejecutar migraciones o cargar mappings reales. La integración futura debe exponer únicamente eventos aprobados a un reader read-only y conservar el comportamiento fail-closed ante conflictos.
