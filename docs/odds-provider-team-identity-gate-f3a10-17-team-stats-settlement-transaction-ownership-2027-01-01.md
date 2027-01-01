# F3a.10.17 — propiedad transaccional de estadísticas y settlement

Fecha: 2027-01-01
Rama: `staging/p0-security`
PR: #6 (abierto, draft; no fusionado)

## Objetivo

Extender la propiedad explícita de transacciones desde F3a.10.16 a dos etapas restantes que se ejecutan dentro de tareas compuestas: estadísticas de equipos y liquidación de predicciones.

## Cambios

- `pipeline.refresh_team_stats(db, matches, *, commit=True)`: añade parámetro keyword-only. El valor predeterminado mantiene el commit histórico para callers directos/legacy.
- `pipeline.settle_predictions(db, *, commit=True)`: misma política de compatibilidad.
- `tasks.refresh_prematch_odds()`: invoca `refresh_team_stats(..., commit=False)`; cuotas, fixtures y estadísticas permanecen bajo la transacción de la tarea hasta que el pipeline de decisión confirme.
- `tasks.recalculate_ratings_and_top5()`: invoca `settle_predictions(..., commit=False)`; la liquidación no confirma por separado los resultados ingeridos antes de completar las siguientes etapas.
- Los callers legacy `run_cycle()` y usos directos conservan el comportamiento predeterminado `commit=True`.

## Corrección de regresiones de lifecycle

Se reconciliaron cuatro assertions desalineadas:
- Los tests de llamadas directas a `attach_fixtures()` y `ingest_results()` verifican que el commit predeterminado sigue siendo durable después de un error posterior del caller.
- Los tests de tareas compuestas verifican que un fallo posterior en estadísticas o settlement revierte la ingesta previa no confirmada.

No se cambia la semántica de `session_scope()`; se hace explícita la responsabilidad de cada función mediante el argumento `commit`.

## Límites conocidos

- No se convierte todo el ciclo de pipeline en una transacción única.
- `run_all()` conserva commits por lote sport/día.
- `recompute_ratings()`, `refresh_injuries()`, `refresh_news()`, `refresh_weather()`, `predict_all()` y Top 5 mantienen sus límites existentes; requieren auditoría individual antes de diferir sus commits.
- No se cambian migraciones, esquemas, proveedores ni backfills.

## Validación

Pruebas de regresión relevantes: `backend/tests/test_legacy_session_lifecycle.py`.
El CI anterior #1283 falló por assertions contradictorias con la política esperada y por commits internos todavía presentes en estadísticas y settlement. El CI del SHA que incorpora este bloque debe considerarse pendiente hasta obtener el resultado de GitHub Actions para ese SHA exacto.

## Commits de implementación

- Pipeline: `cc03cbe833216dce767ee52b9cdd9f4b65e9e1ce`
- Tasks: `99fe373cbc7cd9ce93aa95fd1f8477b02f3ca559`
- Lifecycle tests: `d32e90ef96f4ae105ec5dea9da6102c9b1bbccbc`
