# Gate F1 — inventario de identidades de eventos y equipos (31 dic 2026)

Estado: inventario estático de código completado para las rutas principales de Soccer y NBA. No se consultaron proveedores ni se ejecutaron backfills.

## Alcance y método

Inspección de:
- `backend/app/ingest/odds_api.py`
- `backend/app/ingest/api_football.py`
- `backend/app/ingest/api_sports.py`
- `backend/app/pipeline.py`
- `backend/app/models.py`
- `backend/app/ingest/names.py`
- `backend/app/providers/odds/observation_views.py`

El inventario distingue identidad de evento, identidad de equipo, ruta de creación/actualización y evidencia disponible. No afirma equivalencia entre IDs de proveedores cuando el código no la demuestra.

## 1. Modelo canónico actual

### Match
`Match` tiene:
- PK local `id`.
- `sport`, `league`, `ext_id`.
- `home_id`, `away_id` como FK a `Team`.
- `kickoff`, estado y resultado.
- `fixture_id` opcional, documentado como ID de API-Football.

La unicidad actual es `(league, ext_id)`. No hay namespace explícito del proveedor asociado a `ext_id`; por tanto, el campo no es un crosswalk universal. `fixture_id` tampoco está actualmente protegido por una restricción de unicidad compuesta proveedor/competición/temporada.

### Team
`Team` tiene `sport`, `name`, `short` y `api_id` opcional. La unicidad es `(sport, name)`, más índice único `(sport, api_id)`. `api_id` está comentado como ID de API-Football y no es un registro multi-proveedor de identidades.

## 2. Soccer — fuentes e identidades

### The Odds API (cuotas)
- `OddsApi._normalize` toma `ev["id"]` y lo devuelve como `ext_id`.
- Las observaciones conservan `provider="the_odds_api"` y `provider_event_id=str(ev["id"])`.
- `pipeline.ingest_odds` llama a `upsert_match` usando ese `ext_id`.
- La identidad de equipos llega como nombres `home_team` y `away_team`; no se conserva un ID de equipo de proveedor en el DTO de observación.

### API-Football (fixtures/resultados)
- `ApiFootball._fixture` conserva `fixture_id`, nombres y `home_api_id` / `away_api_id`.
- `ingest_results` crea/actualiza el Match con `ext_id=f"af-{fixture_id}"` y asigna `fixture_id`.
- `attach_fixtures` busca el Match con ese ID prefijado y, si lo encuentra, adjunta `fixture_id`.
- Los IDs de equipos de API-Football se copian a `Team.api_id` únicamente si el campo aún está vacío.

### Riesgo de cruce
`upsert_match` llama a `find_match`. Si no existe `(league, ext_id)`, `find_match` puede devolver un Match por los mismos `home_id/away_id` y kickoff dentro de ±14 horas. Si ese Match fue creado desde The Odds API, puede conservar el `ext_id` original aunque posteriormente se le adjunte `fixture_id`. La proximidad temporal y los equipos aproximados no constituyen prueba suficiente de identidad de evento.

## 3. NBA — fuentes e identidades

### The Odds API (cuotas y resultados recientes)
- Cuotas: `OddsApi._normalize` devuelve `ext_id=ev["id"]`; observaciones usan `provider_event_id`.
- Resultados: `OddsApi.scores` también devuelve `ext_id=ev["id"]`.
- Las dos rutas pueden converger mediante el ID del mismo proveedor, pero la base de datos no registra el namespace del proveedor en `Match`.

### API-Sports (histórico)
- `ApiSports.finished_games("NBA")` obtiene `game.id` y construye `ext_id=f"as-NBA-{gid}"`.
- Nombres y fecha/hora se normalizan, pero el resultado no expone ni persiste un vínculo explícito con el ID de evento de The Odds API.
- `team_for` para deportes no Soccer utiliza `us_short` y busca por `Team.short`; no crea una identidad externa de equipo por proveedor.

### Riesgo de cruce
Los IDs de The Odds API y API-Sports no son intercambiables. No se encontró en estas rutas una tabla o campo que demuestre equivalencia. La normalización de nombre corto de NBA reduce variantes textuales, pero no es evidencia de que dos IDs de evento correspondan al mismo partido.

## 4. Identidad de equipos y orientación

- Soccer usa `best_match` con umbral y heurística de inclusión de cadenas; puede producir una coincidencia aproximada, no una identidad certificada.
- NBA usa `us_short` y catálogo local `us_teams.json`; el modelo conserva el nombre y short, pero no el ID de equipo de API-Sports ni el de The Odds API.
- El orden home/away se mantiene en el DTO y Match, pero el cruce debe comprobar explícitamente orientación. No debe aceptar inversión home/away, neutralidad distinta, cambio de sede ni reprogramación como equivalencia automática.
- Los nombres de outcomes de cuotas son nombres de equipo; `build_executable_markets` sólo los mapea a home/away mediante coincidencia normalizada exacta cuando recibe los nombres canónicos del evento. Esto resuelve outcome→lado dentro de una observación, no provider-event→Match.

## 5. Matriz de evidencia

| Fuente | Identidad de evento disponible | Identidad de equipo disponible | Persistencia actual | Uso admisible |
|---|---|---|---|---|
| The Odds API Soccer odds | provider + event ID en observaciones; `ext_id` en Match legacy | nombres home/away | observaciones en DTO/cache; Match/OddsSnap legacy | identidad de origen, pendiente de crosswalk |
| API-Football Soccer fixtures | fixture ID; `af-` prefijo en ext_id | IDs API-Football + nombres | Match.fixture_id; Team.api_id opcional | candidato fuerte a identidad Soccer, requiere namespace/competición |
| The Odds API NBA odds/scores | event ID; `ext_id` | nombres home/away | Match legacy y DTO de observación | identidad de origen, pendiente de crosswalk |
| API-Sports NBA games | game ID; `as-NBA-` prefijo | nombres, sin IDs de equipo persistidos en Team | Match legacy | identidad de origen, no equivalente a Odds API por defecto |

## 6. Reglas para el resolver F2

El resolver offline debe:
1. Requerir provider + provider_event_id no vacíos y namespace explícito.
2. Aceptar vínculo exacto sólo cuando la procedencia y semántica del ID estén probadas.
3. Para cross-provider, exigir evidencia estructurada de ambos equipos (IDs externos resueltos a Team canónico), liga/deporte, orientación y kickoff con zona horaria y tolerancia documentada.
4. Rechazar o poner en cuarentena: nombres aproximados sin IDs, kickoff como única señal, home/away invertidos, liga/deporte incompatibles, eventos duplicados/ambiguos, neutrales o reprogramaciones sin evidencia de continuidad.
5. Ser determinista, idempotente y seguro ante concurrencia; conservar auditoría de resolución/corrección.
6. No sobrescribir identidad previa. Una corrección debe crear una nueva decisión auditada, no mutar silenciosamente la historia.
7. Mantener separado el enlace de evento del mapeo de equipos: resolver equipos no implica que dos eventos sean el mismo evento.

## 7. Evidencia offline que falta

Antes de implementar F2/F3:
- Fixtures representativos de The Odds API Soccer y NBA con IDs de equipos/eventos documentados, no sólo nombres.
- Fixtures representativos de API-Football Soccer y API-Sports NBA con IDs externos y metadatos de liga/temporada.
- Casos de orientación invertida, sede neutral, kickoff movido, doble cartelera NBA, eventos homónimos y partidos repetidos.
- Evidencia documental de estabilidad y alcance de cada ID externo.
- Política de tolerancia de kickoff y tratamiento de reprogramaciones por deporte.

No se deben descargar fixtures de proveedores ni gastar créditos para completar este inventario sin autorización específica. Se pueden crear fixtures sintéticos offline sólo después de fijar el contrato de evidencia y etiquetarlos claramente como sintéticos.

## 8. Conclusión y estado de Gate F

- F1 inventario estático de rutas/identidades: completado para fuentes principales revisadas.
- F2 resolver puro offline: no iniciado; bloqueado por contrato de evidencia cross-provider y fixtures representativos.
- F3 ORM/migración del crosswalk: no iniciado.
- F4 shadow mapping: no iniciado.
- F5 snapshot→Prediction: no iniciado.
- F6 Top5 read path: no iniciado.

Este documento no cambia runtime, esquema, migraciones, predicciones, cuotas ni consumidores. No consulta proveedores, no hace backfill y no consume créditos.
