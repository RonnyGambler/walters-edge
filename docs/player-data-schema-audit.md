# WolfEdge — auditoría del esquema de jugadores y lesiones

**Fecha:** 30 de diciembre de 2026  
**Rama revisada:** `staging/p0-security`  
**HEAD inicial de la auditoría:** `9766922e8635ab1c242c6e567140b7aa2718edd8`  
**Actualización:** 30 de diciembre de 2026, tras el cambio de corte temporal de lesiones en `07d5e7f` y sus tests en `91c2a66`.  
**Tipo:** auditoría estática del código y migraciones; no se consultó la base de datos ni se ejecutaron APIs de proveedores deportivos.

## 1. Resultado ejecutivo

El esquema actual **no contiene un histórico de rendimiento individual de jugadores** para SOC ni NBA. Los datos disponibles son de equipo/partido, y existe una tabla genérica de lesiones. Por tanto, no es posible estimar de forma empírica el valor de reemplazo de un jugador ni su impacto individual con el histórico actualmente representado por estos modelos.

No se debe crear aún un modelo de impacto numérico ni rellenar `player_values.json`. La próxima implementación debe empezar por un contrato de observación individual y una captura de datos con procedencia y tiempo de disponibilidad; la cobertura de proveedores y el crosswalk deben validarse antes de cualquier ingestión.

## 2. Inventario verificado en código

### SOC

- `TeamStat` almacena una fila por equipo/fixture con fecha, venue, rival, marcador, xG, córners, tarjetas, fuente y `updated_at`.
- `FixtureStatsSync` registra estado/reintentos y omisiones de estadísticas detalladas por fixture, no estadísticas individuales.
- `ApiFootball.fixture_stats()` normaliza estadísticas agregadas de cada equipo. No lee alineaciones, minutos, sustituciones ni estadísticas de jugador.
- En la versión inicial de esta auditoría, `ApiFootball.injuries_on()` descartaba el ID del jugador. Corrección incorporada el 30 dic 2026: ahora valida y devuelve `team_api_id` y `player_api_id`; `ApiFootballInjuries.fetch()` conserva ambos. La proyección posterior a `InjuryRec` todavía pierde esos IDs.
- El worker de estadísticas detalladas solo escribe `TeamStat`; no genera registros de jugador.

### NBA

- `NBATeamGameObservation` guarda observaciones append-only por proveedor, partido y equipo: puntos, intentos de tiro, tiros libres, rebotes ofensivos, pérdidas, fecha de observación y versión del normalizador.
- No almacena box score por jugador, minutos, titularidad, rotación, on/off, posesiones individuales ni IDs canónicos de jugadores.
- La auditoría anterior de WolfEdge identificó además que no existe un crosswalk validado de `Match` a `provider_game_id`. La tabla de equipo no resuelve ese bloqueo.

### Lesiones comunes

- `InjuryRec` contiene `team_id`, nombre libre de jugador, posición opcional, estado, flag QB, `value`, `backup_value`, proveedor y `fetched_at`.
- Faltan: ID de jugador del proveedor, ID canónico interno, ID de competición/temporada, fixture asociado, estado de cobertura, `observed_at` separado de `available_at`, vigencia del reporte, historial de cambios y una restricción de identidad/idempotencia.
- `player_values.json` no contiene valoraciones para SOC/NBA (ni NFL/MLB). `injuries.json` está vacío.
- No hay un modelo de alineaciones SOC ni de minutos proyectados. El gate de alineaciones existente se limita a QB NFL y porteros NHL.

## 3. Hallazgos de integración relevantes

1. **La tabla de lesiones no es un historial.** `refresh_injuries()` borra las filas del deporte para los equipos existentes y vuelve a insertar el snapshot recibido. Se pierde la secuencia histórica de cambios de estado, salvo el snapshot que sobreviva en la tabla. El filtro de `team_state()` reduce el riesgo de lookahead para snapshots conservados, pero no recupera versiones anteriores ya reemplazadas.
2. **La identidad de jugador no es estable en persistencia.** El adaptador de API-Football emite `team_api_id` y `player_api_id`. La proyección legacy `InjuryRec` no persiste esos IDs; sin embargo, la resolución del equipo en `refresh_injuries()` ya usa `Team.api_id` exacto y sport-scoped, sin fuzzy matching por nombre para el proveedor API-Football. IDs ausentes/inválidos o sin crosswalk hacen que se rechace la actualización completa de ese snapshot antes de borrar las filas anteriores.
3. **No se conoce la disponibilidad histórica real.** `fetched_at` aproxima cuándo WolfEdge recibió el snapshot; no registra cuándo el proveedor publicó el dato ni cuándo el dato se hizo visible. No basta para reconstruir con rigor qué se sabía antes de un kickoff histórico.
4. **El corte temporal de lesiones está ahora alineado con el kickoff en las dos rutas revisadas.** `team_state()` y `Data.players()` solo consumen snapshots con `fetched_at` en `[kickoff - 36 horas, kickoff)`. La corrección evita usar un snapshot posterior al partido o relativo al reloj actual en lugar del kickoff objetivo. Sigue sin resolver la pérdida de historial ni demostrar cuándo el proveedor publicó el parte.
5. **Los valores por defecto no son estimaciones.** Cuando el valor individual está ausente, se convierte en cero. En el motor, una baja con valor cero produce impacto numérico cero; esto no significa que el jugador no tenga importancia.
6. **Estado desconocido no es disponibilidad confirmada.** La fuente API-Football no informa una lesión para cada jugador del roster. La ausencia de fila o un archivo vacío no puede interpretarse como «plantilla completa».
7. **La ingesta de lesiones no puede validar cobertura por competición.** El snapshot no guarda competición/temporada ni un indicador de cobertura completa/incompleta; un resultado vacío o parcial no puede certificarse como un parte exhaustivo.

## 4. Qué puede reutilizarse

- Identidad de equipo SOC vía `Team.api_id` y fixture canónico `Match.fixture_id` / `ext_id = af-...`.
- Resultados y estadísticas de equipo `TeamStat`, con la validación recíproca y temporal ya existente.
- `FixtureStatsSync` como patrón de estado de cobertura/reintentos por fixture, pero no como tabla de estadísticas de jugador.
- Provenance y snapshots inmutables del subsistema shadow, como patrón de auditoría.
- `NBATeamGameObservation` como patrón append-only/versionado para observaciones NBA de equipo; no ampliar esa tabla para meter filas de jugador.

## 5. Contrato mínimo antes de migrar

Diseñar una tabla append-only independiente, provisionalmente `player_game_observations`, con:

- `sport`, `competition`, `season`, `provider`, `provider_game_id`;
- `provider_player_id`, `provider_team_id`, y crosswalk interno versionado cuando exista;
- `game_date`, `observed_at`, `available_at`, `normalizer_version`;
- minutos/tiempo de juego, titularidad/rol si la fuente lo entrega, y estadísticas brutas tipadas;
- metadatos de cobertura, estado de validación y referencia al payload/snapshot de origen;
- unicidad por proveedor, partido, jugador y versión temporal; no sobrescribir correcciones.

No asumir que SOC y NBA comparten exactamente las mismas estadísticas: compartir identidad, procedencia, temporalidad y control de calidad; mantener métricas específicas por deporte en payload/tabla especializada o esquema versionado. Definir el contrato final después de seleccionar fuentes y comprobar campos reales.

Para lesiones, diseñar un historial separado de reportes/estados con ID estable del jugador, equipo proveedor, fuente, `observed_at`, `available_at`, fecha de expiración y cobertura por competición/fecha. No convertir `InjuryRec` directamente en el dataset histórico ni sobrescribir el histórico con el snapshot actual.

## 6. Secuencia recomendada

1. Auditar cobertura por liga/temporada y los campos exactos del proveedor elegido, sin ejecutar peticiones de datos.
2. Definir crosswalk de jugador y partido; rechazar matches ambiguos por nombre.
3. Diseñar migración append-only y pruebas de identidad, duplicados, correcciones y lookahead.
4. Añadir un importador offline que acepte fixtures de prueba y no invoque red.
5. Validar con un pequeño conjunto histórico ya disponible y medir cobertura real antes de calcular valor de jugador.
6. Construir primero un baseline SOC de contribución por rol/minutos y nivel de reemplazo, con abstención cuando no haya muestra.
7. Mantener lesiones/impactos en shadow y comparar OOS antes de cualquier integración en el motor.
8. NBA permanece bloqueado hasta seleccionar fuente compatible y validar crosswalk de partidos y jugadores.

## 7. Corrección incremental incorporada

- `team_state()` y `Data.players()` aplican el mismo intervalo temporal: `fetched_at >= kickoff - 36 horas` y `fetched_at < kickoff`. `Data.players()` normaliza además un kickoff naive como UTC, en coherencia con el contrato del pipeline.
- Tests de regresión para ambas rutas cubren snapshots recientes, el límite inferior exacto de 36 horas, snapshots posteriores al kickoff, el instante exacto del kickoff y snapshots de 37 horas. La prueba de `Data.players()` también cubre kickoff naive. Los tests de esta secuencia quedaron validados en los workflows #999 y #1001–#1007; los cuatro runs #1004–#1007 de la preservación de IDs terminaron `success`.
- Limitación pendiente: `InjuryRec` sigue siendo una tabla de snapshot reemplazable, sin IDs estables de jugador ni historial de cobertura/estados. La corrección no habilita backtesting individual ni permite inferir que un roster está sano cuando no hay filas.

## 8. Restricciones preservadas

- No se consultó ni modificó la base de datos de producción.
- No se hicieron llamadas a API-Football, LUMA, BALLDONTLIE ni otros proveedores.
- No se descargaron históricos ni se iniciaron backfills.
- No se consumieron créditos de API-Football ni de proveedores deportivos; Firecrawl se usó únicamente para recuperar documentación pública. No se añadieron proveedores ni dependencias.
- No se cambió `player_values.json`, el esquema de `InjuryRec`, stakes ni modelos live. Solo se ajustó el filtro temporal de lectura de lesiones en `team_state()` y `Data.players()`; no se añadió lógica de valoración individual.
- No se creó migración ni se desplegó nada.


## 9. Auditoría estática del contrato API-Football para player stats y lineups (30 dic 2026)

**Alcance:** lectura del código de staging y documentación pública oficial; no se ejecutaron peticiones a la API, no se usó una clave y no se consultó el dashboard de la cuenta. Por tanto, esta sección define campos documentados y límites publicados, pero no certifica cobertura efectiva de una competición/temporada concreta de WolfEdge.

### Endpoints y campos documentados

| Endpoint | Identidad y datos | Uso previsto / límite |
|---|---|---|
| `GET /leagues?id={league}&season={year}` | Devuelve la temporada y `coverage`, incluidos `fixtures.lineups`, `fixtures.statistics_fixtures`, `fixtures.statistics_players`, `players` e `injuries`. | Consultar primero por cada pareja liga-temporada. `true` es cobertura declarada, no garantía de que cada partido tenga datos completos. |
| `GET /fixtures/lineups?fixture={id}` | Por equipo: `team.id`, formación, entrenador y sus IDs; `startXI` y suplentes con `id`, nombre, dorsal, posición y cuadrícula. | Alineación de partido. La respuesta puede estar vacía antes de publicación; no convertir una respuesta vacía en «sin cambios» ni en alineación confirmada. La documentación de API-Football indica que la disponibilidad suele ser próxima al kickoff y puede variar por competición. |
| `GET /fixtures/players?fixture={id}` | Estadísticas por jugador y equipo; incluye `games.minutes`, titularidad/entrada como suplente, posición, rating, goles, asistencias, tiros, pases, tackles, duelos, dribbles, faltas, tarjetas y penaltis. | Fuente de rendimiento por partido; solo después de que el partido tenga estadísticas publicadas y con control de campos nulos. |
| `GET /players?league={id}&season={year}&page={n}` | Perfil del jugador con ID estable del proveedor y bloques de estadísticas de temporada por equipo/competición: apariciones, alineaciones, minutos y métricas ofensivas/defensivas. | Importación estacional, no sustituto de las observaciones por partido. Respuesta paginada; documentación oficial indica 20 jugadores por página y que el plan Free de 2026 permite acceder solo a las tres primeras páginas. |
| `GET /players/squads?team={id}` | Plantilla actual y jugador ID, nombre, dorsal y posición. | Referencia para roster actual; no constituye un roster histórico ni confirma disponibilidad para un partido. |

### Comparación con la implementación de WolfEdge en este HEAD

- `ApiFootball.fixture_stats()` solo consume `/fixtures/statistics` y normaliza métricas agregadas por equipo (xG, córners y tarjetas).
- `ApiFootballStats.fetch()` expone actualmente `fixtures_between`, `last_fixtures`, `fixture_stats` y `h2h`; no expone `/fixtures/lineups`, `/fixtures/players`, `/players` ni `/players/squads`.
- `FixtureStatsSync` y `sync_fixture_stats()` solo certifican el intento/cobertura de estadísticas de equipo. No certifican player stats ni lineups.
- `InjuryRec` sigue sin guardar `player_api_id` ni `team_api_id`. A diferencia de la versión inicial auditada, `injuries_on()` ya no elimina `player.id`: el adaptador conserva ambos IDs hasta `ApiFootballInjuries.fetch()`. `refresh_injuries()` valida ambos y resuelve el equipo por `Team.api_id` exacto, pero `player_api_id` no se guarda en `InjuryRec`.
- No existe en el repositorio una observación append-only de rendimiento por jugador ni un historial versionado de alineaciones. La identidad de equipo puede reutilizar `Team.api_id`; el partido puede vincularse mediante el `Match.fixture_id` canónico, sujeto a comprobar reciprocidad y deporte/competición.

### Restricciones de cobertura y coste relevantes

- La cobertura se declara por liga y temporada, no debe inferirse a partir de otra temporada ni de otra competición. Incluso con un flag `true`, API-Football advierte que puede faltar información de partidos o campos individuales.
- La guía oficial publicada el 26 oct 2026 indica que el plan Free disponible en 2026 limita el histórico a las temporadas Year-4 a Year-2 y el acceso a `/players` a las tres primeras páginas. La guía de inicio indica 20 resultados por página. Estos límites deben confirmarse en el dashboard de la cuenta antes de diseñar un importador real; no se ha comprobado la cuenta ni se ha solicitado ninguna página.
- El presupuesto interno de WolfEdge permanece en 85 peticiones/día. Una importación completa de jugadores por liga puede superar ampliamente ese presupuesto; no se debe incorporar al ciclo de 30 minutos ni recorrer páginas automáticamente.
- La guía oficial describe que `GET /fixtures?id=...` puede incluir bloques `events`, `lineups`, `statistics` y `players` y que el parámetro `ids` puede agrupar hasta 20 fixtures cuando el plan lo permite. Esta opción debe verificarse con el plan real antes de usarla; no se ha añadido al cliente.

### Decisión técnica

1. No añadir todavía migraciones ni polling. Primero crear un inventario de cobertura por las seis competiciones prioritarias y temporada, usando únicamente información disponible localmente o documentación; la cobertura efectiva por liga/temporada queda **pendiente de verificación con el proveedor**.
2. Mantener separados los datasets: `player_game_observations` para rendimiento por partido; snapshots append-only de lineups; historial de lesiones. Compartir IDs/provenance/temporalidad, no mezclar semánticas.
3. Clave natural mínima candidata para observación de partido: proveedor + fixture ID + team ID + player ID + tipo de dato/versión de observación. Rechazar filas sin IDs o con equipo ajeno al fixture.
4. Guardar `observed_at` de WolfEdge y `available_at` del proveedor cuando exista evidencia; si API-Football no expone cuándo publicó un registro, no inventar ese timestamp. Para backtests, no tratar `fetched_at` como hora histórica de publicación.
5. Lineups: guardar por separado estado de cobertura (`covered`, `not_covered`, `not_yet_published`, `empty_unknown`, `provider_error`) y cada snapshot observado; solo etiquetar confirmado cuando el proveedor devuelva ambos equipos y XI completos con IDs válidos.
6. Temporada `/players` puede servir como control agregado y roster histórico, pero no reconstruye por sí sola la cronología de minutos ni qué información estaba disponible antes de cada kickoff. Las observaciones de partido son la base preferida para modelar contribución individual.
7. SOC continúa primero. NBA permanece bloqueado por selección de proveedor/crosswalk; no reutilizar este contrato de campos de fútbol como si fuera universal.

**Fuentes públicas consultadas (documentación del proveedor):**
- [API-Football: How to get started with API-Football (13 mar 2026)](https://www.api-football.com/news/post/how-to-get-started-with-api-football-the-complete-beginners-guide) — estructura de respuestas, paginación de `/players`, 20 filas por página y límites del plan Free.
- [API-Football: How to get all data from a league (26 oct 2026)](https://www.api-football.com/news/post/how-to-get-all-data-from-a-league-with-api-football) — cobertura por liga-temporada, player stats, fixture details, temporadas del plan Free y acceso paginado.


## 10. Normalización offline de player stats y lineups

Se incorporó `backend/app/ingest/player_data.py` como capa pura de normalización, separada del cliente HTTP y de la persistencia:

- `normalize_fixture_players()` valida el fixture, los dos IDs esperados de equipo y los IDs de jugador; conserva los bloques de estadísticas originales y proyecta minutos, posición, rating y flag de suplente sin convertir valores nulos en cero.
- `normalize_fixture_lineups()` conserva formación, entrenador, titulares y suplentes. Rechaza IDs duplicados dentro de la alineación o entre equipos, y solo marca `confirmed` si están presentes ambos equipos esperados y cada XI contiene once IDs válidos y únicos.
- Las respuestas incompletas se marcan como `partial`; si no se suministra el crosswalk de los dos equipos esperados, la cobertura queda `unverified`. En player stats, `both_teams_present` solo certifica la presencia de ambos equipos y de bloques estadísticos para los jugadores devueltos; no demuestra por sí sola que el proveedor haya cubierto a todos los jugadores posibles.
- El normalizador no llama a API-Football, no reserva presupuesto, no escribe en DB y no incorpora `available_at` inventado. El caller futuro deberá adjuntar provenance y hora real de observación; la disponibilidad histórica del proveedor sigue siendo desconocida cuando no se publica.
- Se añadieron siete pruebas offline en `backend/tests/test_player_data_normalization.py`, incluyendo nulos, IDs ajenos, duplicados entre rivales, equipos ausentes y XI incompletos. Workflow **52707946701 (run #999)** completó **success** en el commit `72ea199fd31473940479966bd3198fe1fa47d7d8`, con migraciones, validador del ledger y suite backend/PostgreSQL completados.

**Límite deliberado:** esta capa no añade endpoints a `ApiFootball` ni `ApiFootballStats`, no se integra en los ciclos live, no persiste observaciones y no habilita backfills. Antes de conectar una ingestión real se necesita verificar cobertura efectiva por liga-temporada, el crosswalk canónico y el presupuesto disponible.


## 11. Corrección de trazabilidad de lesiones — 30 dic 2026

La etapa siguiente de la auditoría encontró y corrigió una pérdida de identidad en la frontera del proveedor:

- `ApiFootball.injuries_on()` valida que cada elemento contenga `team` y `player` como objetos y que `team.id` y `player.id` sean enteros positivos (sin aceptar booleanos, strings, cero ni negativos). Emite `team_api_id` y `player_api_id`.
- `ApiFootballInjuries.fetch()` propaga ambos IDs y el contexto `league`, `league_api_id`, `season`, `query_date` y `fixture_api_id` cuando existe en el payload; conserva también `status_raw` y `reason_raw` sin sustituirlos por el estado normalizado.
- `backend/app/pipeline.py::refresh_injuries()` resuelve la identidad del equipo SOC por `(sport='SOC', api_id=team_api_id)`, no por nombre. Valida también `player_api_id`; ante IDs inválidos o equipo sin crosswalk, rechaza la actualización antes de borrar el snapshot anterior.
- **Punto de pérdida restante:** `InjuryRec` persiste `team_id` interno y nombre de jugador, pero no `player_api_id`, `fixture_api_id`, liga/temporada ni cobertura. El snapshot sigue siendo replaceable; no es historial ni crosswalk de jugador. No se debe enlazar jugadores por nombre.
- La próxima decisión de diseño es separar una observación append-only de reportes de lesión, conservando IDs de proveedor y provenance, antes de alterar `InjuryRec`. El contrato de `docs/player-data-contract.md` define los campos y gates; no se ha creado migración ni tabla.

### Validación de CI de la etapa de preservación de IDs

Los workflows #1004–#1007 (runs `52708949535`, `52708960538`, `52708982618` y `52708992833`) terminaron con conclusión **success** para la preservación inicial de IDs. La siguiente implementación también quedó validada: #1008 (`52709648111`) para resolución exacta del equipo, #1009 (`52709672960`) para las pruebas de identidad/preservación del snapshot, #1014 (`52709799502`) para el conjunto completo de cambios de identidad/provenance y #1016 (`52710045776`) para la retención de estado/motivo originales. Los runs #1014 y #1016 completaron migraciones PostgreSQL, validación de scripts/ledger y tests backend/ledger, incluyendo concurrencia PostgreSQL. #1016 valida el último código/tests en `30e5e44`; el HEAD actual de PR `6d2a786` es documental.

**Alcance de esta validación:** confirma el código y las pruebas sintéticas del adaptador/identidad. No valida persistencia de IDs en `InjuryRec`, cobertura histórica real, publicación temporal del proveedor ni crosswalk canónico; esos puntos siguen pendientes. No se realizaron llamadas a proveedores, backfills, migraciones nuevas, cambios de stake, merge ni despliegue.


## 12. Consumidores actuales y límite del crosswalk de jugador

La revisión de los dos consumidores legacy confirma que preservar el ID en el adaptador y resolver el equipo por ID exacto no crea todavía una unión individual dentro del motor:

- `backend/app/pipeline.py::team_state()` consulta `InjuryRec` por `team_id` y ventana temporal; construye el objeto legacy `Injury` con nombre, estado, flag QB y valores. No consulta ni puede validar `player_api_id` porque el modelo no lo persiste.
- `backend/app/engine/pipeline.py::Data.players()` también consulta `InjuryRec` por `team_id` y corte temporal; proyecta lado, valor, valor de reemplazo, estado normalizado y flag QB. Ni siquiera incluye el nombre del jugador en la salida que consume el motor.
- Por tanto, **no existe hoy un join de lesiones a rendimiento individual ni un crosswalk de jugador en el camino live**. El `player_api_id` preservado en la frontera del proveedor no modifica los inputs actuales del motor y no debe presentarse como impacto individual habilitado.
- La siguiente etapa correcta es una nueva ruta de observaciones append-only con IDs de proveedor, cobertura y tiempo de observación, seguida de un crosswalk verificado y una evaluación shadow aislada. No ampliar el comportamiento legacy ni calcular valores hasta tener muestra y temporalidad suficientes.


## 13. Diseño append-only de lesiones: hallazgo de cobertura y propuesta

La revisión del contrato actual confirma que una sola tabla de observaciones por jugador sería insuficiente: no puede representar una consulta sin resultados, una respuesta parcial o un error del proveedor sin inventar filas de jugadores. Por eso el contrato ahora separa:

1. **injury_report_fetches**: una fila por extracción/consulta, con liga/temporada, fecha solicitada, observed_at, coverage status, número de resultados, versión del normalizador y hash/error sanitizado.
2. **injury_report_observations**: cero o más filas de jugadores ligadas a esa extracción, con IDs provider player/team, fixture provider ID, campos originales y normalizados, hash y crosswalks canónicos opcionales.

Hallazgos que condicionan el esquema:

- El adaptador actual obtiene query_date como fecha solicitada y season por configuración del endpoint. Ninguno de esos valores prueba cuándo API-Football publicó una lesión. provider_published_at debe seguir NULL mientras el proveedor no lo aporte explícitamente.
- El adaptador actual no establece observed_at; el futuro caller de persistencia debe fijarlo una sola vez al recibir la respuesta, UTC y timezone-aware, y propagarlo a todas las observaciones de ese lote.
- Una respuesta vacía no permite distinguir por sí sola «sin lesiones», «sin cobertura» o «sin datos publicados». Debe guardarse como extracción empty_unknown salvo evidencia documental de cobertura completa. Un HTTP 200 tampoco autoriza complete.
- fixture_api_id es un ID de fixture del proveedor, no un Match.id interno. match_id debe quedar nullable hasta validar el crosswalk exacto por proveedor/liga/equipos.
- player_api_id debe sobrevivir aunque no haya player_id canónico. El crosswalk se verifica por namespace (sport, provider, provider_player_id) y no por nombre/apodo/dorsal.
- No usar valid_until si la fuente no publica una vigencia; no inventar TTL para lesiones.
- La idempotencia debe distinguir reintento del mismo payload (no duplicar) de corrección posterior (insertar nueva versión/hash). Se deja como gate de diseño antes de migración para no congelar una clave incorrecta.
- Las observaciones no deben alimentar team_state() ni Data.players() en la primera fase; primero almacenamiento aislado, cobertura, crosswalk y evaluación shadow.

El contrato detallado se encuentra en docs/player-data-contract.md, sección 10. Es una propuesta, no una implementación. No se han añadido modelos, migraciones, workers, llamadas al proveedor ni cambios en DB. Próximo trabajo: concretar la matriz de estados de cobertura y los casos de idempotencia mediante pruebas puramente sintéticas antes de proponer Alembic.


### 13.1 Hallazgo adicional: se pierde el alcance de consultas vacías

`ApiFootballInjuries.fetch()` recorre cada combinación de liga y día, invoca `injuries_on()` y concatena todas las filas en una sola lista. La interfaz `fetch() -> list` no devuelve un registro por consulta. En consecuencia:

- Si una liga/día devuelve `[]`, el hecho de que esa consulta se ejecutó y quedó vacía desaparece.
- Si varias ligas/días se mezclan, una fila no lleva un identificador de extracción/lote que permita reconstruir inequívocamente su consulta de origen; los campos `league` y `query_date` ayudan para filas positivas, pero no representan scopes vacíos ni errores.
- La capa registry/pipeline solo recibe la lista plana, por lo que no puede distinguir una consulta omitida, una respuesta vacía ni una consulta que falló entre otras exitosas.

La primera implementación append-only debe introducir un resultado por consulta (`fetch scope + rows + outcome`) o una interfaz paralela, sin romper el contrato legacy de lista. Debe conservar incluso scopes vacíos y fallidos. La matriz `complete/partial/empty_unknown/not_covered/provider_error` y la clave de idempotencia por `fetch_id` se especifican en la sección 10.5–10.6 de `docs/player-data-contract.md`.


### 13.2 Interfaz de captura por scope y pruebas sintéticas

Se añadió `ApiFootballInjuries.fetch_reports()` en `backend/app/ingest/injuries.py`, sin sustituir ni cambiar el método legacy `fetch()`. La interfaz paralela devuelve un objeto por combinación liga/día y preserva los scopes vacíos (`empty_unknown`), los scopes con filas sin exhaustividad demostrada (`partial`) y los fallos `SourceError` (`provider_error`). Incluye liga/provider ID, temporada, query date, recuento y filas; no inventa `observed_at` ni marca ninguna respuesta como `complete`. Se añadió una prueba offline que simula las tres salidas y verifica que los tres scopes se conservan. La interfaz aún no está conectada al registry/pipeline ni escribe en DB.


### 13.3 Envelope determinista e idempotencia probada sin DB

Se añadió `backend/app/ingest/injury_envelopes.py` como frontera pura entre el resultado por scope y una futura capa de persistencia. El helper valida IDs provider positivos, fechas ISO, cobertura, recuentos y `observed_at` timezone-aware; normaliza este último a UTC y calcula hashes SHA-256 sobre JSON canónico.

La semántica implementada y probada:

- Reutilizar `fetch_id` y `observed_at` en un retry produce el mismo envelope.
- Una nueva consulta real usa otro fetch ID/observed_at aunque el payload sea igual; conserva el mismo hash de payload.
- Una corrección crea un hash distinto y no muta el envelope anterior.
- IDs de fixture NULL se conservan y participan en la identidad de deduplicación.
- Duplicados idénticos de jugador/equipo/fixture se colapsan; la misma identidad con contenido contradictorio se rechaza.
- Un player ID asignado a dos team IDs en el mismo fetch se rechaza.
- Scopes vacíos/error/no cubiertos se preservan sin observaciones sintéticas; `complete` no se infiere ni se promociona.

Los tests están en `backend/tests/test_injury_envelopes.py`. La capa todavía no escribe en DB y no define constraints SQL: la futura persistencia debe insertar fetch + observaciones dentro de una transacción, reutilizar fetch ID al reintentar esa escritura y respetar append-only. La revisión posterior añadió un gate fail-closed: `coverage_status=complete` exige `coverage_evidence_ref` no vacío, que también queda incluido en el hash; los estados de cobertura de tipo inválido se rechazan con `ValueError`. El workflow #1023 (run `52712226988`) completó `success`, incluidos migraciones, validación del ledger, suite backend y concurrencia PostgreSQL; el código/test commit `6f60d1a` quedó validado. Las dos pruebas adicionales de este refinamiento aún requieren su propio CI.


### 13.4 Escritor append-only transaccional, todavía sin integración

Se añadió `backend/app/ingest/injury_persistence.py`, un writer genérico que recibe sesión SQLAlchemy y clases ORM explícitas; no crea modelos ni tablas. Inserta fetch + observations dentro de un savepoint y deja el commit/rollback de la transacción exterior al caller. Un fallo al insertar una observación revierte también el fetch padre. Los retries con el mismo `fetch_id` comparan header, timestamp UTC y todas las observaciones; solo un contenido idéntico devuelve `already_persisted`. Un ID reutilizado con contenido diferente o un conjunto persistido incompleto se rechaza sin mutación.

Tests offline añadidos en `backend/tests/test_injury_persistence.py`: inserción conjunta, retry idempotente, conflicto de retry, nuevo fetch append-only, rollback de transacción exterior, rollback ante constraint failure, scopes sin observaciones y fixture NULL. Workflow #1028 (run `52726346983`) ejecutó migraciones y validación del ledger correctamente, pero falló un test de rollback exterior porque el modo legacy de transacciones SQLite trató la liberación del savepoint como commit exterior. Los otros tests pasaron (597 passed, 1 failed). Se corrigió el fixture SQLite para emitir `BEGIN` explícito y reproducir la semántica de savepoint/rollback de PostgreSQL. Workflow #1029 (run `52726602869`) está en curso sobre el test corregido; todavía no se declara validado.

No se han añadido modelos ORM, migraciones, constraints productivas, llamadas a API-Football, consumo de créditos, backfills, workers ni integración con el registry o los motores. Antes de una migración futura, las tablas deberán imponer unicidad de `fetch_id`, FK/índice de observaciones y unicidad de identidad por fetch; la estrategia de unicidad con fixture NULL en PostgreSQL sigue pendiente. El writer no es concurrency-safe por sí solo sin esas constraints.
