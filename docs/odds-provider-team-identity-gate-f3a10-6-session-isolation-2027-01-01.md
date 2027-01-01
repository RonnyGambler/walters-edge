# F3a.10.6 — aislamiento de sesión SQLAlchemy para shadow observer (2027-01-01)

## Resultado de F3a.10.5

El workflow #1263 (run `53097019209`) terminó con `success` para el SHA de código `820409aa6fc1016fc9ad1b847eac4d7c500c3ae7`. Migraciones, validación de ledger y suite backend/ledger con concurrencia PostgreSQL finalizaron correctamente. F3a.10.5 queda aprobado por CI.

## Objetivo

Probar que el observer shadow puede evaluar datos cercanos a una unidad de trabajo SQLAlchemy sin crear, modificar, borrar ni forzar persistencia ORM. Este bloque es deliberadamente una prueba de aislamiento del observer, no una integración del observer en los writers productivos.

## Tests añadidos

Archivo: `backend/tests/test_team_link_shadow_session_isolation.py`.

1. Equipo SOC con ID legacy: la observación `legacy_unknown` no ensucia la sesión ni altera api_id, city, name o short; un flush posterior no cambia los valores persistidos.
2. Equipo todavía inexistente en backfill: observación `candidate_only` con canonical_team_id null no crea un Team ni añade objetos a la sesión.
3. Conflicto de IDs legacy: la observación conserva ambos IDs en el evento y no modifica el valor local.
4. Boundary desconocido: no genera evento y tampoco modifica la sesión.

Los tests usan SQLite en memoria y no realizan llamadas a proveedores.

## Límites explícitos

- No se conectó el observer a `pipeline._link_api_team`, `attach_fixtures`, `ingest_results`, `historical_backfill._team` ni `_upsert_fixture`.
- No se cambió el comportamiento actual de esos writers.
- No se implementó persistencia de eventos, schema, migración, crosswalk ni enforcement.
- Estas pruebas no demuestran atomicidad entre escritura de Team y telemetría; eso requiere un diseño de writer/outbox transaccional revisado antes de integración.
- No se ejecutó backfill ni se consultaron APIs deportivas.

## Validación

- 4 tests nuevos escritos.
- Workflow #1265 (run `53097234397`) está **in_progress** y contiene el nuevo archivo de tests; su `head_sha` es `555c9da5c47af3393605b00b9e4f470eb6c4d5d8`. El HEAD actual del PR es `06ef6b8729a8b765536244d458c0e92c400ab7f5`, que solo normaliza las expresiones de timestamp del mismo test; esa revisión exacta todavía no tiene un run final verificado. No declarar el gate aprobado hasta validar CI para el HEAD actual.
- F3a.10.5: CI aprobado en workflow #1263.
- Branch: `staging/p0-security`; PR #6 continúa draft y sin merge.
