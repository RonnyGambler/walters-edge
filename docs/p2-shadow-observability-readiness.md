# P2 — preparación de observabilidad y evaluación shadow SOC/NBA

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** auditoría estática y propuesta; no se conectó telemetría nueva ni se ejecutó colección con datos reales.

## Resumen

WolfEdge ya tiene una base shadow útil: predicciones inmutables sin stake, versión de motor, cutoff temporal, snapshot de features/fuentes y evaluadores separados por deporte. Sin embargo, esto todavía no constituye un sistema operativo completo de observabilidad/drift.

La colección programada revisada está implementada para SOC. NBA permanece deshabilitado hasta resolver el mapping verificable entre Match y provider game. Los informes walk-forward pueden resumirse en un sobre común, pero las métricas siguen siendo específicas por deporte y no existe en este alcance un ciclo integral que una cobertura, calidad de inputs, forecast, evidencia de resultados y alertas accionables.

## Capacidades presentes

- `ShadowPrediction` conserva market, sport, league, engine_version, feature_cutoff, predicted_at, prediction, feature_snapshot, source_snapshot, market_snapshot, result y settled_at.
- La unicidad evita duplicar la misma predicción por partido/mercado/versión de motor.
- El collector SOC usa solo xG verificado localmente y registra predicciones stake-free.
- El collector informa considerados, registrados, ya existentes, historial insuficiente e inválidos.
- El registry separa motores SOC y NBA y evita routing cruzado.
- `walkforward_summary` conserva deporte, versión, ventana, evaluados, skipped, scope, métricas y cierta procedencia.
- Los evaluadores existentes no activan calibración ni stakes.

## Gaps de observabilidad

### O1 — No hay ledger operativo de cada ejecución de colección

El informe de colección es un objeto devuelto por la función. No es una serie persistida y consultable de runs con hora de inicio/fin, ventana, parámetros, cobertura, errores clasificados y versión de código.

**Propuesta:** definir primero un contrato de run report inmutable, con run_id, sport, engine_version, started_at/completed_at, cutoff, scope, considered, recorded, already_recorded, insufficient_history, invalid, rejected-by-reason y estado. No crear tabla antes de revisar si el scheduler/telemetría actual ya satisface el contrato.

### O2 — Falta un denominador de cobertura verificable

“Sin predicción” puede significar no había fixture, identidad sin resolver, cobertura de fuente ausente, historial insuficiente, datos inválidos o error interno. Un conteo agregado no distingue todas esas causas.

**Propuesta:** reportar elegibles → considerados → excluidos por causa → predicciones persistidas; incluir cobertura por liga/temporada y estado de identidad/fuente. No llamar “abstención del modelo” a un fallo de ingesta.

### O3 — Drift no está definido como un único número

El drift debe separar al menos:
- **Input/data drift:** distribución, missingness, frescura, cobertura y cambios de proveedor/normalizador.
- **Prediction drift:** distribución de probabilidades, márgenes, xG/pace y frecuencia de abstención.
- **Calibration/performance drift:** Brier/Log Loss (SOC) y MAE/RMSE (NBA), con intervalos y baselines.
- **Market drift:** diferencias entre snapshot disponible al forecast y cierre, solo cuando exista histórico de cuotas lícito y temporalmente válido.

No usar un umbral global ni mezclar métricas de Soccer y NBA.

### O4 — Falta incertidumbre y comparación con baselines en los resúmenes

Los resúmenes actuales incluyen métricas medias, pero la interpretación necesita tamaño de muestra, cobertura, incertidumbre, desglose temporal/competición y comparación con baseline.

**Propuesta:** cada informe debe incluir N, skipped, cobertura, intervalos de confianza, distribución de errores, baseline simple y versión exacta. SOC debe informar Brier/Log Loss y calibración por bins; NBA debe informar MAE/RMSE por equipo/partido y baseline de liga/últimos promedios. No presentar NBA MAE/RMSE como edge de spread o probabilidad de ganador.

### O5 — Resultados no son todavía una fuente de verdad as-of

Los labels actuales pueden depender de Match mutable o de la última observación conocida hoy. Esto limita cualquier alarma de degradación: si el target cambia retrospectivamente, la métrica puede cambiar sin que el sistema distinga corrección de degradación.

**Propuesta:** no activar alarmas de performance definitivas hasta que la evaluación consuma la resolución de evidencia con cutoff y vista original-as-known/latest-approved explícitos.

### O6 — Acciones de alerta deben ser no destructivas

Una alerta debe abrir revisión, nunca reajustar parámetros ni activar un modelo automáticamente.

**Propuesta:** estados informativos (healthy/degraded/insufficient_evidence/blocked), alertas con evidencia y periodo, deduplicación/cooldown, registro de acknowledgement y rollback manual. Ningún cambio automático de modelo, calibración, stake o proveedor.

## Contrato de métricas recomendado

| Capa | SOC | NBA | Acción permitida |
|---|---|---|---|
| Ingesta/cobertura | xG, fixtures, identity, freshness | game/team mapping, box-score coverage | alertar y abstener |
| Features | xG distributions, missingness, source/version | efficiency, pace, missingness, source/version | alertar y abstener |
| Predicción | 1X2 probabilities, xG, score distribution | points projections, margin distribution solo con venue | alertar |
| Calibración | Brier, Log Loss, reliability bins | solo métricas de puntos hasta validar mercado | revisión |
| Resultado | evidence-backed as-of label | evidence-backed as-of label + venue | revisión |
| Mercado | odds snapshot real y timestamp | odds snapshot real y timestamp | análisis; no stake automático |

## Secuencia recomendada

1. Mantener collectors actuales stake-free; no habilitar NBA hasta cerrar crosswalk/venue.
2. Definir el contrato de ejecución y clasificación de exclusiones sin persistencia nueva.
3. Añadir pruebas sintéticas para denominadores de cobertura, reintentos, duplicados, fallos y métricas nulas.
4. Incorporar labels evidence-backed as-of a los evaluadores.
5. Añadir baselines e incertidumbre por deporte/competición/periodo.
6. Definir alertas no destructivas con thresholds validados sobre histórico.
7. Solo después, decidir si hace falta tabla/endpoint/dashboard; la UI queda para más adelante.

## No realizado

No se ejecutaron collectors, evaluadores, backfills, consultas a DB real, llamadas a proveedores ni cambios de scheduler. No se añadieron tablas, endpoints, métricas de producción, alertas, calibraciones o stakes. No se afirma drift, rendimiento, edge ni rentabilidad observados.
