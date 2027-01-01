# F3a.10.3 — auditoría de callsites y plan de integración shadow (2027-01-01)

## Estado

Auditoría de solo lectura sobre `staging/p0-security`, HEAD de entrada `22d5f0e02a2bc486b9639066c290913720823f94`.

La validación CI del HEAD exacto terminó correctamente:
- Workflow: Backend P0 tests, run #1258, run ID `53088837556`.
- Job `tests`: success.
- Migraciones: aplicadas en PostgreSQL efímero del workflow.
- Validación del ledger: completada.
- Backend + ledger: **995 passed, 17 warnings, 35 subtests passed**.
- Esto valida el árbol de ese SHA; no certifica mappings reales, comportamiento de proveedor en vivo ni seguridad de datos históricos preexistentes.

## Call sites confirmados

### 1. Escritura legacy desde resultados y fixtures

En `backend/app/pipeline.py`:
- `ingest_results` llama a `_link_api_team` para home y away después de crear/actualizar el Match (aprox. líneas 140–141).
- `attach_fixtures` hace lo mismo para los fixtures próximos (aprox. líneas 178–179).
- `_link_api_team` carga `Team` y, si `api_id` entrante es truthy y `Team.api_id` está vacío, asigna directamente `t.api_id = api_id` (aprox. líneas 158–165).
- La asignación no conserva referencia de evidencia ni distingue candidato de mapping verificado. Si el campo ya tiene un valor distinto, no lo reemplaza, pero tampoco registra el conflicto.

### 2. Consumidores del campo legacy

En `backend/app/pipeline.py::refresh_team_stats`:
- Omite el equipo solo cuando no existe o no tiene `api_id`.
- Usa ese valor para `ApiFootball.last_fixtures`, compara IDs de local/visitante y consulta estadísticas de fixture.
- Por tanto, un valor legacy sin procedencia demostrada puede alimentar estadísticas.

En `backend/app/pipeline.py::refresh_injuries`:
- Para Soccer + `api_football_injuries`, busca el equipo por coincidencia exacta `Team.sport == SOC` y `Team.api_id == team_api_id`.
- Si no existe, rechaza el lote antes de borrar la instantánea anterior. Esta conducta fail-closed protege la instantánea, pero la coincidencia exacta no demuestra por sí sola la procedencia del mapping.

En `backend/app/views.py::h2h`:
- Lee `home.api_id` y `away.api_id` para la clave de caché y la consulta API-Football.
- Un valor legacy desconocido puede alimentar H2H.

En `backend/app/engine/pipeline.py::Data._soc_sync`:
- Convierte los IDs de equipos del proveedor en campos `home_api_id` y `away_api_id` entregados a `_upsert_fixture`.
- La persistencia posterior debe auditarse junto con el helper `_upsert_fixture`; este gate no afirma que ese camino escriba directamente `Team.api_id`.

## Evaluación de F3a.10.2

El observer puro:
- Está implementado y compuesto con el adaptador F3a.9 y el envelope F3a.10.1.
- No acepta evidencia verificada, no muta Team, no persiste, no registra logs ni métricas y no consulta proveedor/DB.
- Los 11 tests del observer están incluidos en el árbol del SHA validado por CI #1258.

El observer todavía no está conectado a los callsites. Conectarlo sin un destino de eventos no daría trazabilidad durable; escribir un evento en DB exigiría schema/writer/migración y una autorización de implementación separada. No se introduce esa persistencia en este gate.

## Siguiente secuencia segura

1. Auditar `_upsert_fixture` y todos los caminos que crean/actualizan `Team.api_id`; buscar también lecturas adicionales del campo fuera de los cuatro consumidores anteriores.
2. Definir una interfaz de observación no autoritativa y un destino de telemetría con límites claros. El observer no puede cambiar el resultado legacy mientras esté en shadow.
3. Añadir pruebas de regresión para candidate, legacy_unknown, conflict y rejected en ambos callsites, demostrando que la observación no altera `Team.api_id`, `city`, fixtures ni el flujo transaccional.
4. Añadir tests de no-regresión para consumidores (stats, injuries, H2H) antes de cualquier enforcement. Separar lectura legacy de identidad verificada.
5. Solo después, proponer la implementación de crosswalk verificado Soccer y la política de abstención de consumidores. No promover IDs por mera coincidencia.

## No realizado / límites

- No se modificó runtime, ORM, schema ni migraciones.
- No se escribió ni actualizó `Team.api_id`; no se insertó telemetry.
- No se llamaron APIs deportivas, no se consumieron créditos, no se hizo backfill.
- No se modificó NBA ni NFL/MLB/NHL.
- No se hizo merge, deploy ni cambio Cloudflare.
- F3a.8 runtime enforcement sigue pendiente; crosswalk real Soccer/NBA sigue pendiente.
