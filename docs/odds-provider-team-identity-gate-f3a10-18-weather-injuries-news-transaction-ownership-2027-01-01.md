# F3a.10.18 — propiedad transaccional de clima, lesiones y noticias

Fecha: 2027-01-01
Rama: `staging/p0-security`
PR: #6 (abierto, draft; sin merge)

## Objetivo

Extender el contrato explícito `commit` a tres funciones de refresco que antes confirmaban internamente su sesión: clima, lesiones y noticias.

## Cambios runtime

- `refresh_weather(db, matches, *, commit=True)`
- `refresh_injuries(db, *, commit=True)`
- `refresh_news(db, matches, max_teams=20, *, commit=True)`

Cada función conserva el comportamiento legacy por defecto (`commit=True`). Los callers que poseen una transacción mayor pueden pasar `commit=False`.

Las tareas `refresh_weather()`, `refresh_injuries()` y `refresh_news()` ahora pasan `commit=False`, dejando el commit al `session_scope()` que posee la tarea. El paso posterior `_decide()`/ `run_all()` conserva sus propios límites de commit por lote; este cambio no pretende hacer atómico todo el pipeline.

## Pruebas

Se añadieron pruebas parametrizadas para:
- Verificar rollback del caller cuando cada función se invoca con `commit=False`.
- Verificar que el valor predeterminado sigue confirmando y sobrevive a una excepción posterior del caller.
- Verificar que cada tarea pasa `commit=False` y que el fallo posterior de decisión revierte los cambios pendientes.

Las pruebas usan SQLite en memoria y providers falsos/no-op; no realizan llamadas externas ni consumen créditos.

## Límites

- No se modifican `recompute_ratings()`, `run_all()`, Top 5 ni Combo.
- No se cambia la política de commits por lote de `run_all()`.
- No se cambian migraciones, proveedores, datos compartidos ni backfills.

## Validación CI

El bloque se considera pendiente hasta que GitHub Actions complete el workflow para el SHA exacto de las pruebas.

## Commits

- Pipeline: `580082600f001d695179508c4689e43b6c680a5e`
- Tasks: `4f883470851d24759109718cc42e78063d7b352a`
- Pruebas de función: `ed1b79e633b8dc8a52bed8ac434ca750c57b4d87`
- Pruebas de task lifecycle: `2e3d9312106dbc0772b5b6d704de0930017d0748`
