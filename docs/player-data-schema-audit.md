# WolfEdge — auditoría del esquema de jugadores y lesiones

**Fecha:** 30 de diciembre de 2026  
**Rama revisada:** `staging/p0-security`  
**HEAD inicial de la auditoría:** `9766922e8635ab1c242c6e567140b7aa2718edd8`  
**Actualización:** 30 de diciembre de 2026, tras el cambio de corte temporal de lesiones en `07d5e7f` y sus tests en `91c2a66`.  
**Tipo:** auditoría estática del código y migraciones; no se consultó la base de datos ni proveedores.

## 1. Resultado ejecutivo

El esquema actual **no contiene un histórico de rendimiento individual de jugadores** para SOC ni NBA. Los datos disponibles son de equipo/partido, y existe una tabla genérica de lesiones. Por tanto, no es posible estimar de forma empírica el valor de reemplazo de un jugador ni su impacto individual con el histórico actualmente representado por estos modelos.

No se debe crear aún un modelo de impacto numérico ni rellenar `player_values.json`. La próxima implementación debe empezar por un contrato de observación individual y una captura de datos con procedencia y tiempo de disponibilidad; la cobertura de proveedores y el crosswalk deben validarse antes de cualquier ingestión.

## 2. Inventario verificado en código

### SOC

- `TeamStat` almacena una fila por equipo/fixture con fecha, venue, rival, marcador, xG, córners, tarjetas, fuente y `updated_at`.
- `FixtureStatsSync` registra estado/reintentos y omisiones de estadísticas detalladas por fixture, no estadísticas individuales.
- `ApiFootball.fixture_stats()` normaliza estadísticas agregadas de cada equipo. No lee alineaciones, minutos, sustituciones ni estadísticas de jugador.
- `ApiFootball.injuries_on()` devuelve `team_api_id`, nombre del equipo, nombre del jugador, tipo y motivo. La normalización actual descarta el ID del jugador y no conserva un ID estable de lesión/fixture en `InjuryRec`.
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
2. **La identidad de jugador no es estable.** El flujo actual depende del nombre del jugador y nombre del equipo; el endpoint API-Football entrega un team provider ID, pero `refresh_injuries()` vuelve a resolver el equipo por nombre y no conserva ese ID en la lesión.
3. **No se conoce la disponibilidad histórica real.** `fetched_at` aproxima cuándo WolfEdge recibió el snapshot; no registra cuándo el proveedor publicó el dato ni cuándo el dato se hizo visible. No basta para reconstruir con rigor qué se sabía antes de un kickoff histórico.
4. **El consumo de lesiones no es uniforme.** El pipeline legacy `team_state()` carga lesiones sin filtro de frescura. La ruta de `Data.players()` filtra por 36 horas respecto al reloj actual, no respecto al kickoff objetivo. Cualquier reutilización para backtesting requiere corregir y probar explícitamente el corte temporal.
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

- `team_state()` solo carga lesiones cuyo `fetched_at` está en `[kickoff - 36 horas, kickoff)`. Esto evita utilizar un parte obtenido después del comienzo del partido o un snapshot excesivamente antiguo.
- Tests de regresión: snapshot reciente pre-kickoff aceptado; snapshot posterior, exactamente en kickoff y de 37 horas excluido.
- Limitación pendiente: `InjuryRec` sigue siendo una tabla de snapshot reemplazable, sin IDs estables de jugador ni historial de cobertura/estados. La corrección no habilita backtesting individual ni permite inferir que un roster está sano cuando no hay filas.

## 8. Restricciones preservadas

- No se consultó ni modificó la base de datos de producción.
- No se hicieron llamadas a API-Football, LUMA, BALLDONTLIE ni otros proveedores.
- No se descargaron históricos ni se iniciaron backfills.
- No se consumieron créditos ni se añadieron proveedores/dependencias.
- No se cambió `player_values.json`, `InjuryRec`, motores, stakes ni modelos live.
- No se creó migración ni se desplegó nada.
