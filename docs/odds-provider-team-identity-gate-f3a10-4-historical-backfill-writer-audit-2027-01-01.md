# F3a.10.4 — hallazgo adicional: writer de identidad en historical_backfill (2027-01-01)

## Revisión adicional

Al inspeccionar `backend/app/engine/historical_backfill.py` en `staging/p0-security`, se confirmó que la auditoría F3a.10.3 debía ampliar su inventario: existe un writer adicional de `Team.api_id` fuera de `backend/app/pipeline.py`.

### Writer confirmado: `historical_backfill._team`

El helper:
- Busca primero `Team.sport == "SOC"` y `Team.api_id == api_id`; rechaza más de un resultado.
- Si encuentra el provider ID, busca también por nombre y rechaza si el nombre pertenece a otro Team.
- Si no existe Team con ese provider ID ni Team con ese nombre, crea `Team(..., api_id=api_id)`.
- Si existe Team por nombre y `api_id` está vacío, asigna directamente `team.api_id = api_id`.
- Si el ID existente difiere, levanta conflicto.

`_upsert_fixture` valida fixture ID y ambos team IDs positivos/distintos, llama a `_team` para home y away, y luego crea/actualiza el Match. Por tanto, el camino de historical backfill tiene su propia regla de escritura y no pasa por `pipeline._link_api_team`.

### Implicaciones para shadow observer

- F3a.10.2 actualmente solo permite boundaries `pipeline.attach_fixtures` y `pipeline.ingest_results` en el envelope.
- No se debe etiquetar falsamente `historical_backfill._team` como uno de esos dos boundaries.
- Antes de conectar el observer a este camino, ampliar de forma explícita y testeada el catálogo de boundaries permitidos, o definir un adapter de observación dedicado.
- El hecho de que el backfill valide IDs y conflictos estructurales no constituye por sí mismo evidencia independiente de correspondencia canónica; la procedencia y verificación del mapping siguen siendo requisitos separados.

## Lecturas downstream adicionales

`backend/app/engine/pipeline.py::Data._soc_sync` obtiene IDs de equipos del fixture API-Football y los entrega a `_upsert_fixture`. Además, su flujo de fixtures en vivo busca equipos por coincidencia exacta `Team.sport == SOC` + `Team.api_id`. Esto confirma que el campo legacy es consumido para asociación de fixtures, además de estadísticas, lesiones y H2H descritos en F3a.10.3.

## Decisión de seguridad

No se modifica ninguno de estos writers ni readers en este gate. El próximo cambio de runtime debe cubrir conjuntamente:
1. `pipeline._link_api_team` (ingest_results / attach_fixtures);
2. `historical_backfill._team` (y su caller `_upsert_fixture`);
3. consumidores `refresh_team_stats`, `refresh_injuries`, `views.h2h` y `engine.pipeline.Data._soc_sync`.

No basta con instrumentar un solo writer: hacerlo dejaría un camino alternativo capaz de poblar `Team.api_id` fuera de la política de identidad.

## Límites

Auditoría de código únicamente. Sin cambios runtime/ORM/schema/migración, sin llamadas a proveedores, sin backfill ejecutado, sin persistencia de eventos, sin merge/deploy y sin cambios Cloudflare.
