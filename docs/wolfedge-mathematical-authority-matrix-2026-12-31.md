# WolfEdge — matriz de autoridad matemática (Bloque A)
**Corte:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**HEAD de referencia:** `cd08a98fdceb4a33269bf6d30c3222274d7ff1ab`  
**Tipo:** auditoría estática de código; no es una certificación de rendimiento.

## 1. Objetivo
Identificar quién produce, transforma, persiste y consume cada magnitud matemática para que exista una sola autoridad backend. La matriz distingue hechos observados de hipótesis pendientes de confirmar.

## 2. Flujo observado

```text
Resultados / Match / TeamStat / OddsSnap / lesiones / clima
                  |
                  v
        backend/app/pipeline.py
          |                  |
          |                  +--> WaltersEngine (legacy)
          |                         |
          |                         +--> RatingRec
          |                         +--> Prediction
          |
          +--> módulos shadow SOC/NBA (rutas separadas)
                         |
                         +--> ShadowPrediction / evidencia
                         +--> analysis.v1 adapters (no conectados a Top5)
                                   |
                                   v
                           API / Top5 / UI / ledger
```

Este diagrama representa las rutas observadas, no afirma que todas las rutas shadow estén desconectadas de cada consumidor en cada endpoint. Esa conexión se verificará en la siguiente fase del inventario.

## 3. Matriz de campos

| Magnitud | Definición que debe regir | Productor/ruta observada | Consumidor observado | Estado |
|---|---|---|---|---|
| Rating | Estimación de fuerza del equipo, con deporte, escala, cutoff y versión | `pipeline.py::recompute_ratings` invoca `ENGINE.power_ratings`; `walters.py` | pipeline, motor de predicción y registros | **Divergencia:** ruta legacy es productora operativa |
| Delta | Diferencia entre margen/estimación del modelo y línea, en unidad explícita y con signo | `WaltersEngine.evaluate` y otras rutas | calibración, Prediction, Top5 | **Semántica mixta:** debe distinguirse Delta firmado, Delta del lado y escala normalizada |
| Probabilidad raw | Probabilidad derivada de un modelo concreto antes de calibración | WaltersCore/legacy y funciones de calibración | calibración, Prediction y análisis | **Múltiples rutas:** identificar por deporte/mercado/versión |
| Probabilidad calibrada | Probabilidad post-calibración, con calibrador y dataset/versionado identificables | `calibration.py::apply_platt`, consumido por motores | Prediction/Top5/UI | **Riesgo de identidad:** no basta el booleano `calibrated` |
| Probabilidad de mercado | Probabilidad implícita de cuotas observadas, con outcomes completos | `no_vig_probs` y pipeline de cuotas | edge y UI | **Revisar** origen, antigüedad, book y mercado |
| Edge | Diferencia entre probabilidad del modelo y mercado no-vig, en puntos porcentuales | `calibration.edge_pct` | Prediction, Top5, stake | **Revisar** que ambos operandos compartan outcome/side/line/time |
| EV | Valor esperado neto, con payout, odds, push/void y liquidación | `calibration.stake_decision` y código histórico frontend | UI / stake | **No asumir consistencia** entre mercados |
| Confianza | Calidad de evidencia/modelo, no probabilidad de ganar | `top5.py::confidence` | Top5/UI | **Definición actual:** score heurístico 0–100 |
| Stake/units | Exposición autorizada tras gates de modelo, precio, riesgo y límites | `calibration.units_for_edge` / `stake_decision`, Top5 | Prediction/Top5/UI | **Requiere autoridad única y gates explícitos** |

## 4. Hallazgos comprobados

### A1 — El pipeline operativo usa el motor legacy
En `backend/app/pipeline.py`, la constante `ENGINE` es una instancia de `WaltersEngine`; `recompute_ratings` llama a `ENGINE.power_ratings`. La existencia de `WaltersCore.ratings_asof` no cambia por sí sola el productor que alimenta `RatingRec`.

**Impacto:** los cambios en WaltersCore pueden no afectar ratings operativos. El versionado de calibración debe identificar al productor real, no solo el nombre de un motor objetivo.

### A2 — El contrato analysis.v1 no es todavía la autoridad de Top5
`backend/app/analysis_contract.py` valida una envoltura que separa identidad, temporalidad, cobertura, estimaciones, mercado, incertidumbre y evaluación. El módulo es un validador puro, no el productor central ni una puerta de entrada demostrada de Top5.

`backend/app/api/top5.py::build_candidates` lee `Prediction` y construye `Candidate`; `compute` entrega los candidatos a `Top5Selector`.

**Impacto:** el contrato y la ruta legacy coexisten. No debe afirmarse que analysis.v1 ya gobierna decisiones del Top5.

### A3 — Top5 filtra por edge y calibrated, pero la procedencia es débil
`backend/app/engine/top5.py::Top5Selector.select` descarta candidatos sin edge/cuota, edge >= 13, no calibrados, datos incompletos, edge bajo y confianza inferior al umbral. Luego calcula unidades con `units_for`.

En `api/top5.py::build_candidates`, los valores se copian desde `Prediction`: `model_prob`, `implied_prob`, `edge_pct`, `delta`, `calibrated`, además de precio desde `OddsSnap`.

**Impacto:** el selector no recalcula la procedencia ni demuestra que probabilidad, cuota, mercado y edge sean del mismo snapshot/versionado. Es necesario verificar el writer de Prediction y las reglas de sincronización.

### A4 — La confianza del Top5 es un score heurístico, no probabilidad
`top5.py::confidence` pondera completitud (30), estabilidad (25), liquidez (20), consistencia (15) y frescura (10). Devuelve score 0–100 y etiquetas alta/media/baja.

**Impacto:** la UI y textos no deben presentar este score como probabilidad de ganar ni como precisión estadística.

### A5 — La ruta Top5 tiene un fallback por Delta bajo
El selector separa candidatos con Delta >= 1.5 de candidatos con Delta < 1.5. En el último paso puede añadir un candidato de relleno con la advertencia `baja confianza (delta < 1.5)`, sujeto a los demás filtros.

**Impacto:** auditar si el producto quiere completar cinco picks o abstenerse. La cantidad objetivo no debe debilitar el estándar de evidencia; la abstención debe ser un resultado válido.

### A6 — Calibración está centralizada parcialmente, pero el identificador de motor es genérico
`calibration.py` define `PRODUCTION_ENGINE_VERSION = "walters-core-v2"` y un mapa de versiones por deporte que inicialmente asigna esa misma versión a todos los deportes. La configuración de calibración por deporte exige procedencia y métricas, pero ese identificador debe concordar con el productor que realmente emite la predicción.

**Impacto:** no atribuir una calibración a SOC/NBA shadow si el pipeline sigue produciendo predicciones legacy. Corregir metadatos antes de migrar o activar.

### A7 — Mercados de tres resultados no se pueden tratar como binarios
`walters_core.py::evaluate` marca explícitamente un mercado que contiene `draw` como `mercado_3way_no_soportado`; la ruta descrita de 1X2 shadow mantiene su contrato independiente.

**Impacto:** conservar 1X2 como distribución de tres resultados; no inferir un mercado binario o reutilizar un único no-vig de dos lados.

## 5. Pruebas requeridas antes de modificar el flujo
1. Paridad de probabilidad/edge/EV entre productor backend y consumidores, por mercado.
2. Mismo snapshot: cuota, book, línea, selección y timestamp vinculados al edge.
3. Rechazo de cuota sintética, ausente, inválida o stale en cualquier salida operativa.
4. Rechazo de calibración con deporte, motor, versión, mercado o dataset incompatibles.
5. Tests de signo y simetría para home/away, spread y total.
6. Tests de abstención: 0–4 picks cuando no hay cinco candidatos válidos; no rellenar con evidencia inferior.
7. Tests que garanticen que confidence no se convierte en probabilidad.
8. Tests de compatibilidad del ledger y de no sobrescritura de registros históricos.

## 6. Preguntas que siguen abiertas
- ¿Qué función exacta escribe cada campo de `Prediction` y con qué odds snapshot?
- ¿Qué endpoints y componentes frontend consumen cada campo y cuáles recalculan?
- ¿Qué campos históricos están disponibles para reconstruir calibrador, versión, cutoff y snapshot de mercado?
- ¿El EV de frontend se usa solo para presentación o participa en cualquier ranking/stake?
- ¿Cómo se representa cada selección/line en spreads y totales, y cómo se liquida push/half-win/half-loss?
- ¿Qué ruta de ratings debe convertirse en autoridad y cuál es la política de transición sin reescribir historia?

## 7. Siguiente paso
Completar el grafo de escritores/lectores: buscar cada escritura de `Prediction`, `RatingRec`, `ShadowPrediction`; cada llamada a `evaluate`, `apply_platt`, `no_vig_probs`, `edge_pct`, `stake_decision`; y cada lectura en API/UI/ledger. Después definir el contrato canónico con ejemplos válidos e inválidos por mercado.

**Estado:** auditoría estática inicial. No se han modificado módulos de runtime, modelos de DB, migraciones, predicciones, calibradores ni stakes.
