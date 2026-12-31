# WolfEdge — Gate F3a: auditoría de evidencia de identidad de equipos (2026-12-31)

## Estado

- Rama auditada: `staging/p0-security`.
- HEAD de PR observado durante esta auditoría: `f1f4efc338ea65b25c1996abe5849c166cdbf7a8`.
- Tipo de cambio de este documento: documentación; no modifica runtime, ORM, esquema ni migraciones.
- Fuentes inspeccionadas directamente en la rama: `backend/app/models.py`, `backend/app/pipeline.py`, `backend/app/ingest/api_football.py`, `backend/app/ingest/api_sports.py`, `backend/app/ingest/odds_api.py`, `backend/app/ingest/names.py`, `backend/app/engine/shadow_collection.py`.

## 1. Soccer — API-Football

### Evidencia positiva encontrada

1. `ApiFootball._fixture()` conserva `home_api_id` y `away_api_id` junto a nombres y fixture ID.
2. `pipeline.ingest_results()` llama `upsert_match()` con `af-{fixture_id}`, después llama `_link_api_team()` para ambos equipos.
3. `pipeline.attach_fixtures()` obtiene fixtures, resuelve los equipos locales y vuelve a aplicar `_link_api_team()`.
4. `Team.api_id` existe y está indexado; hay unicidad `(sport, api_id)`. El comentario del modelo identifica ese campo como ID de API-Football.
5. El flujo de lesiones Soccer ya resuelve equipos por coincidencia exacta `Team.sport == "SOC"` y `Team.api_id == team_api_id`, y falla cerrado si no existe la correspondencia.

### Riesgos y límites

- `team_for()` para Soccer utiliza `best_match()`, una heurística difusa con umbral 0.72 y coincidencia por inclusión. No es evidencia de identidad certificada por sí sola.
- `_link_api_team()` solo escribe el ID cuando `Team.api_id` está vacío. Si el equipo ya tiene un ID distinto, la función lo deja intacto sin registrar conflicto ni cuarentena.
- La unicidad de `(sport, api_id)` evita duplicar el mismo ID en dos equipos SOC, pero no documenta procedencia, competición, historial de cambios ni correcciones.
- El identificador está ligado implícitamente a API-Football por comentario y uso, no por una columna de namespace.
- La asociación de nombre local → Team se decide antes de incorporar el ID externo. Por tanto, un nombre ambiguo o una falsa coincidencia puede contaminar el crosswalk aunque el ID recibido sea válido.

### Decisión Soccer

API-Football proporciona IDs de equipo estructurados que pueden servir como evidencia fuerte, pero la asociación actual no es un crosswalk auditable. No se debe considerar cada valor existente en `Team.api_id` automáticamente certificado hasta revisar conflictos y procedencia.

Para un futuro crosswalk, registrar explícitamente:
- provider = `api_football`;
- provider_team_id;
- canonical team_id;
- sport y, si es necesario, league/competition scope;
- método de resolución y evidencia de origen;
- timestamp de verificación;
- estado y correcciones append-only.

Antes de escribir un vínculo nuevo, exigir que el equipo local se haya identificado con evidencia fuerte. Un conflicto entre ID existente y nuevo debe ponerse en cuarentena; nunca sobrescribirlo silenciosamente.

## 2. NBA — API-Sports y The Odds API

### API-Sports

- `ApiSports.finished_games("NBA")` obtiene `gid` de `g["game"]["id"]` o `g["id"]`.
- El parser conserva el ID solo como parte del texto `ext_id = "as-NBA-{gid}"`.
- Conserva nombres de equipos, fecha y marcador, pero descarta los objetos de equipo y sus posibles IDs.
- No devuelve `home_provider_team_id` ni `away_provider_team_id`; no hay persistencia de esos IDs en `Team`.

### The Odds API

- `OddsApi._normalize()` conserva `home_team` y `away_team` como nombres, y el evento tiene ID propio.
- Las observaciones conservan el ID del evento, pero no existe ID externo de equipo en el contrato normalizado.
- Los resultados NBA también usan el ID de evento de The Odds API; esto no establece equivalencia con API-Sports.

### Catálogo NBA local

- `team_for()` usa `us_short()` para reducir nombres a una abreviatura local y busca `Team.short`.
- `us_teams.json` contiene nombres cortos y metadatos geográficos, no IDs de equipo de API-Sports ni de The Odds API.
- El campo `Team.api_id` está documentado como API-Football; no debe reutilizarse para NBA sin namespace y migración explícitos.

### Decisión NBA

No hay evidencia suficiente en el runtime actual para crear correspondencias verificadas API-Sports ↔ Team ↔ The Odds API. Los IDs de evento tampoco permiten inferir IDs de equipo. Las abreviaturas y nombres sirven para presentación/identificación provisional, no para un crosswalk certificado.

El bloqueo debe permanecer activo hasta que una futura normalización offline preserve los IDs de equipo NBA entregados por API-Sports y exista una fuente independiente/estable para vincular equipos de The Odds API. No se deben obtener ni poblar esos datos mediante llamadas a proveedores en este gate.

## 3. Contrato propuesto para F3a (sin implementación)

Una tabla futura `provider_team_matches` debería contemplar, como mínimo:

- `provider` y `provider_team_id` como identidad externa namespaced;
- `team_id` FK a Team;
- `sport` y alcance opcional de competición/temporada cuando el proveedor lo requiera;
- `resolution_method`, `evidence_hash`, `verified_at`;
- estado de vínculo y mecanismo append-only de corrección/revocación;
- unicidad por identidad externa y protección contra dos equipos canónicos activos para el mismo ID;
- historial de cambios, sin UPDATE/DELETE destructivo de decisiones previas.

No convertir `Team.name`, `Team.short`, fuzzy match, ciudad o proximidad temporal en evidencia suficiente. Los cambios de nombre, franquicias reubicadas, rebrands, equipos homónimos y conflictos deben requerir revisión explícita.

## 4. Fixtures offline necesarios antes de ORM

Preparar fixtures sintéticos, claramente marcados como tales, para:
1. API-Football Soccer: correspondencia exacta de IDs de ambos equipos y liga.
2. Soccer: nombre similar que el fuzzy matcher confundiría, pero IDs externos distintos.
3. Soccer: ID ya asignado a otro Team y conflicto de asignación.
4. NBA API-Sports: payload con game ID y IDs de los dos equipos preservados.
5. NBA The Odds API: payload con nombres/event ID, sin provider team IDs; debe quedar no verificable.
6. NBA: abreviaturas repetidas/ambiguas o cambios de nombre; no auto-resolver.
7. Corrección de vínculo: nueva decisión auditable sin borrar la anterior.

Los fixtures sintéticos prueban el contrato y el fail-closed; no demuestran que las correspondencias del mundo real estén pobladas ni verificadas.

## 5. Resultado y siguiente gate

- Soccer: IDs API-Football disponibles y parcialmente persistidos; asociación inicial basada en nombre puede ser heurística y los conflictos se silencian. Requiere endurecer/probar antes de certificar.
- NBA: IDs externos de equipo no se conservan; no existe crosswalk verificable.
- F3a auditoría de código: completada.
- F3a contrato de evidencia: definido a nivel de diseño.
- F3a fixtures y pruebas: pendientes.
- F3b ORM/migración de crosswalk de equipos: bloqueado hasta cerrar el contrato y probar fixtures.
- F3 event crosswalk: permanece bloqueado hasta disponer de identidades canónicas de equipos verificadas.

## Guardrails

Este gate no llama proveedores, no consume créditos, no ejecuta backfills, no escribe datos, no cambia Prediction/Top5, no aplica migraciones, no modifica `main`, no fusiona PR ni despliega. La migración Cloudflare sigue siendo futura y fuera del alcance.

## 6. Aclaración adicional — contrato NBA ya existente y adaptador API-Sports

Una inspección ampliada de `backend/app/engine/nba_ingestion.py`, `nba_data_contract.py`, `nba_history_store.py`, `nba_history_reader.py` y `NBATeamGameObservation` encontró infraestructura NBA que no estaba descrita en el inventario inicial:

- El contrato `NBATeamGame` requiere provider, provider_game_id, provider_team_id y opponent_provider_team_id.
- `normalize_provider_game()` conserva IDs externos y exige reciprocidad entre los dos equipos.
- `NBATeamGameObservation` almacena provider y IDs de equipo como strings.
- `store_nba_game_observation()` persiste pares de forma append-only/idempotente.
- El lector histórico filtra por proveedor y cutoff y devuelve solo pares recíprocos completos.

**Límite confirmado:** este contrato es provider-neutral y requiere un payload canónico previamente mapeado por un cliente. No equivale a una integración API-Sports. La ruta actual `ApiSports.finished_games()` era independiente y descartaba los IDs de `teams.home.id` y `teams.away.id`; además, `pipeline.ingest_results()` solo usaba nombres, ext_id, fecha y marcador para crear/actualizar Match.

### Corrección incremental realizada

En commit `46f60ad1be52de49aec989bfb2ed4c7433683c50`:
- `ApiSports.finished_games()` ahora incluye `provider="api_sports"`, `home_provider_team_id` y `away_provider_team_id`.
- Los IDs se normalizan como strings no vacíos; valores ausentes/malformados quedan como `None`, nunca se infieren desde nombres.
- Se conserva compatibilidad con los campos previos `ext_id`, `home`, `away`, `kickoff` y marcadores.

Pruebas offline añadidas en `backend/tests/test_api_sports_team_identity.py`:
1. preservación de IDs numéricos y provider;
2. IDs ausentes/malformados quedan sin resolver;
3. IDs string se preservan literalmente.

### Estado de integración

Los IDs ahora sobreviven la normalización de API-Sports, pero todavía no se persisten desde `pipeline.ingest_results()` ni se vinculan a Team. No se debe escribir el valor en `Team.api_id`, cuyo significado actual es API-Football. El siguiente subgate debe decidir el almacenamiento namespaced y conectar, en shadow/offline primero, el payload API-Sports al contrato NBA existente.

Los checks de GitHub para el commit que contiene estas pruebas aún no estaban disponibles al verificar; las pruebas están escritas, no se declaran ejecutadas ni verdes.
