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


## 8. Hallazgos ampliados — grafo de escritores/lectores (31-12-2026)

### A8 — La identidad de cuota y predicción no queda vinculada de forma suficiente (P1)
- `OddsSnap` tiene unicidad `(match_id, market)` y conserva `line`, `price_home`, `price_away`, `price_draw`, `best_home`, `best_away`, `n_books` y `fetched_at`; no conserva en este modelo una identidad explícita de casa/libro ni un identificador de snapshot.
- `Prediction` tiene unicidad `(match_id, market)`, conserva `side`, probabilidades, edge y detalle, pero no tiene columnas explícitas para línea, cuota seleccionada, book, timestamp de cuota, ID de snapshot ni versión del motor.
- `api/top5.py::build_candidates` hace join lógico por partido/mercado: obtiene la predicción y luego toma precio de la última `OddsSnap` para el mismo mercado. La probabilidad/edge persistida puede proceder de un estado anterior al precio mostrado.
- `pipeline.py::upsert_odds` evita retrocesos de timestamp, pero actualiza una fila mutable por partido/mercado; no crea historial inmutable de cada observación.

**Impacto:** no está demostrado que cuota, selección, línea, probabilidad de mercado y edge compartan casa, línea y cutoff. El Top5 puede mostrar una cuota actual junto a un edge previamente calculado. Es un bloqueo para tratar el edge como una magnitud reproducible.

### A9 — Top5 no aplica un rechazo duro por edad de la cuota (P1)
`build_candidates` calcula `age_minutes` usando timestamps de OddsSnap y otros datos. Sin embargo, `_prediction_is_current` comprueba la edad de `Prediction.updated_at`, no la edad individual de la cuota. El selector transforma la frescura en un componente gradual de confidence; no existe en la ruta revisada un gate explícito que rechace siempre una cuota fuera de un máximo contractual.

**Impacto:** una predicción recién actualizada puede acompañarse de una cuota antigua. Definir freshness por fuente y snapshot, y fallar cerrado cuando el precio no sea utilizable.

### A10 — El writer legacy y el registro versionado comparten entidades, con protección parcial (P1)
`pipeline.py::_save_pred` escribe `Prediction` y, cuando recibe `m`, también llama a `_log_model_pred`. El writer legacy deja `ModelPrediction.engine_version = None`; además evita reemplazar filas que ya tengan versión. El comentario del helper indica que existe un writer WaltersCore que lo llama sin `m`, pero su ubicación/alcance debe localizarse por separado antes de concluir cuál ruta se ejecuta en cada deporte.

**Impacto:** el versionado en la tabla de auditoría es una barrera parcial contra sobrescritura, pero no demuestra por sí solo qué writer controla cada Prediction visible ni que `Prediction` esté sincronizada con la fila versionada.

### A11 — La selección Top5 puede relajar el umbral de Delta para completar cupo (P1)
El selector primero prioriza `delta >= 1.5`, después permite un tercer pick del mismo deporte para completar el tamaño y finalmente añade candidatos `delta < 1.5` con warning de baja confianza, siempre que pasen los demás gates. Luego calcula units y descarta unidades por debajo del mínimo.

**Impacto:** la cantidad objetivo puede influir en el estándar de selección. Se mantiene como requisito que 0–4 picks válidos sea un resultado normal y que no se relaje evidencia para llenar cinco.

### A12 — RatingRec sigue sin guardar procedencia/versionado suficiente (P1)
El modelo `RatingRec` conserva team, sport, rating, index y `as_of`; no conserva en esa entidad versión del motor, ventana, número de partidos, fuentes ni configuración. El productor observado `recompute_ratings` calcula con partidos de hasta 420 días y llama a `WaltersEngine.power_ratings`.

**Impacto:** reconstrucción histórica y comparación de ratings por versión/cutoff son limitadas. No alterar la fórmula hasta completar mapa de consumidores y definir una persistencia compatible.

## 9. Contrato mínimo de identidad de mercado (propuesta para evaluación, no implementada)
Toda decisión operativa deberá poder enlazar, como mínimo:
- `match_id`, sport, league, market_type y outcome/selection.
- Línea exacta y convención de signo cuando aplique.
- Precio decimal utilizado y book/provider; mercado/fixture IDs externos cuando existan.
- `odds_observed_at`, `prediction_cutoff`, `predicted_at` y `valid_until`.
- `engine_id/version`, calibrator_id/version y dataset/calibration provenance.
- `p_raw`, `p_cal`, `p_market_no_vig`, método no-vig, `edge_pct`.
- Estado de cobertura/frescura y flags de abstención.
- Regla de settlement aplicable y resultado final versionado.

Este contrato no debe imponerse con migración hasta localizar todos los writers/readers, evaluar compatibilidad y diseñar tests de paridad y rollback.

## 10. Próxima inspección
1. Localizar el writer WaltersCore citado en `_save_pred` y mapear exactamente cómo sincroniza `Prediction` y `ModelPrediction`.
2. Auditar `OddsSnap` normalización/provider mapping: si `price_home/away` son comparables, cómo se elige book y cómo se determina línea/selección.
3. Inspeccionar todas las lecturas de Prediction y OddsSnap en API, UI, combo, calibración y ledger.
4. Auditar liquidación: `settle_predictions` actual contempla totals, spread y h2h con win/loss/push; verificar líneas asiáticas, void y mercados de tres resultados antes de ampliar mercados.


## 11. Aclaración del writer versionado (inspección posterior)
La inspección de `backend/app/engine/pipeline.py` localizó la ruta versionada descrita por el comentario de `pipeline.py::_save_pred`:
- `run_pipeline/process` prepara y evalúa fixtures; el persistidor de la clase `Data` guarda `ModelPrediction` con `engine_version = cal.production_engine_version(sport)`, odds, probabilidades, edge, stake, flags y línea seleccionada.
- El mismo módulo llama a `P._save_pred(...)` sin pasar `m`, lo que escribe la fila `Prediction` visible sin invocar el logger legacy `_log_model_pred`.
- La ruta legacy `backend/app/pipeline.py::_save_pred(..., m=...)` evita reemplazar una fila `ModelPrediction` que ya tenga `engine_version`; si no existe fila versionada, registra una fila legacy con `engine_version=None`.

**Conclusión refinada:** hay dos writers identificables, con una protección explícita para evitar que el legacy reemplace el registro versionado. Sin embargo, ambos convergen en la tabla `Prediction` de unicidad `(match_id, market)`; hace falta comprobar orden/orquestación, carrera entre writers y sincronía entre las filas `Prediction` y `ModelPrediction`. El registro versionado no elimina el problema A8: `Prediction` sigue sin enlazar explícitamente el snapshot de cuota consumido por Top5.

La ruta shadow SOC usa `record_shadow_prediction` en `backend/app/engine/shadow_predictions.py`, que valida temporalidad, identidad de motor y snapshots y persiste `ShadowPrediction` inmutable/idempotente por `(match_id, market, engine_version)`. Es un contrato de auditoría distinto, no evidencia de que Top5 consuma actualmente esa fila.



## 12. Trazabilidad ampliada — API, selector y persistencia (31-12-2026)

### A13 — Top5 sí bloquea predicciones viejas, pero no garantiza frescura de la cuota asociada (P1)
Inspección de `backend/app/api/top5.py`:
- `_prediction_is_current` exige `Prediction.units > 0`, `updated_at < kickoff` y edad de la predicción dentro de `settings.odds_stale_minutes`.
- `build_candidates` carga las filas `OddsSnap` del partido y calcula `age_minutes` con el máximo de antigüedad entre odds y otras fuentes. Ese valor alimenta el score de confianza.
- No hay en `build_candidates` un gate separado que exija que la `OddsSnap` seleccionada exista, sea pregame y esté dentro de su propia ventana máxima antes de construir el candidato. El selector solo exige `Candidate.odds is not None`.

**Corrección de precisión respecto a A9:** existe gate duro de frescura para `Prediction.updated_at`; el hueco confirmado es la falta de gate duro independiente para el snapshot de cuota. No describirlo como ausencia de todo gate de frescura.

### A14 — El precio elegido no cubre el outcome draw y no valida compatibilidad de línea (P1)
- `_price(o, side)` devuelve `price_home` para home/over/yes y `price_away` para cualquier otro lado. No devuelve `price_draw` para `draw`.
- En `build_candidates`, la línea se adjunta únicamente cuando `p.market == "totals"`; no se compara la línea de `Prediction.detail` o `ModelPrediction.line` con la línea de la cuota actual.
- El modelo `OddsSnap` contiene un único registro mutable por `(match_id, market)`, sin identidad de book ni historial append-only de snapshots.

**Impacto:** no se debe interpretar el precio mostrado como prueba de que el edge fue calculado con ese mismo precio/línea. El caso draw requiere contrato 1X2 de tres outcomes, no fallback a away.

### A15 — Top5 y Combinada comparten el pool de candidatos legacy (P1)
`backend/app/api/combo.py` construye candidatos mediante `build_candidates` y los pasa a `Top5Selector.select`; `backend/app/engine/combo.py::legs_from_pool` transforma el pool a legs usando cuota, probabilidad, edge y delta del Candidate. La Combinada, por tanto, hereda los mismos riesgos de procedencia y frescura de odds del Top5; no es una ruta independiente que valide snapshots.

### A16 — El selector tiene abstención parcial, pero el orden de selección puede dejar huecos (P1)
`Top5Selector.select` filtra primero por Delta, ventana, cuota presente, edge, calibración, completitud y confianza. Luego prioriza Delta ≥ 1.5, permite un tercer candidato del mismo deporte y finalmente añade Delta < 1.5 con advertencia. Calcula unidades después de construir `chosen`; si un candidato elegido no alcanza `min_units`, se descarta sin volver a llenar el hueco con el siguiente candidato elegible.

**Impacto:** abstenerse de completar cinco sí es posible, pero el selector no implementa todavía una optimización global que vuelva a recorrer el pool después del filtro de unidades. Debe probarse el resultado esperado y documentarse la política de ranking/abstención.

### A17 — ShadowPrediction tiene un writer inmutable separado, pero no es fuente de Top5 (P2)
`backend/app/engine/shadow_predictions.py::record_shadow_prediction` valida cutoff/predicted_at pregame, snapshots no vacíos y números finitos; persiste idempotentemente por `(match_id, market, engine_version)` y rechaza retries con contenido distinto. La API Top5 inspeccionada sigue leyendo `Prediction`, no `ShadowPrediction`.

**Impacto:** el writer shadow es una base de trazabilidad valiosa; no equivale a integración operativa ni autoriza presentar sus resultados como picks calibrados.

### A18 — La ruta versionada valida odds/stake, pero el contrato de persistencia no cierra identidad de mercado (P1)
`backend/app/engine/pipeline.py::validate_prediction_for_storage` valida probabilidades finitas/rango, cuota > 1, stake/units coincidentes, límites, calibración, completitud y edge schedule. `process` invalida odds ausentes, timestamps ausentes, futuros o más antiguos que `settings.odds_stale_minutes` antes de evaluar.

**Impacto:** son guardrails importantes en el writer; no resuelven la identidad persistida de book/snapshot ni la unión posterior de Top5 entre Prediction y OddsSnap mutable. La corrección debe preservar esos guardrails y añadir trazabilidad, no reemplazarlos.

## 13. Lectores confirmados y prioridades
| Consumidor | Fuente | Campos consumidos | Observación |
|---|---|---|---|
| `api/top5.py::build_candidates` | Prediction + OddsSnap | side, delta, units, model_prob, implied_prob, edge, detail, odds actuales | Join lógico por match/market; no snapshot ID |
| `api/combo.py` | `build_candidates` + Top5Selector | pool validado del Top5 | Hereda la misma procedencia |
| `engine/combo.py::legs_from_pool` | Candidate | odds, model_prob, edge, delta, confidence | No reconstruye no-vig ni settlement |
| `views.py::pred_dict` | Prediction | market, side, tip, delta, units, edge, model/market prob, reasoning/detail | Serializa campos persistidos; no debe recalcularlos |
| UI `docs/js/ui.js` | payload Top5 | edge, confidence score, units | Presenta magnitudes recibidas; revisar todo el frontend legacy antes de retirar cálculos duplicados |
| Walk-forward/calibration scripts | ModelPrediction | p_raw/result y fechas | Evaluación separada de Prediction visible; validar selección de filas/versiones antes de interpretar métricas |

## 14. Decisiones técnicas inmediatas (sin migración todavía)
1. Contrato de odds: snapshot identificable e inmutable, con provider/book, market/outcome, línea y timestamps; si el proveedor solo entrega consenso, registrarlo explícitamente como consenso y no inventar book.
2. La predicción debe guardar referencia al snapshot exacto (o un hash/clave de observación verificable), odds usadas, línea y cutoff que generaron edge.
3. Top5/Combo deben rechazar precio ausente, inválido, post-kickoff, futuro o stale de forma independiente de la edad de Prediction.
4. Para 1X2, exigir tres precios/outcomes y no mapear draw a away. Mantener mercados no soportados en abstención.
5. Después de definir el contrato, añadir tests unitarios para mismatch de línea, odds stale, draw, timestamps, retry/idempotencia y no-fill después de stake filter; solo entonces plantear migración incremental.

**Límites de esta inspección:** revisión estática de los archivos indicados. No se ejecutaron tests ni CI en este paso; no se modificó runtime, esquema, migraciones, calibración, stakes ni datos. La rama de trabajo continúa siendo `staging/p0-security`.


## 15. Auditoría de normalización, persistencia y liquidación (31-12-2026)

### A19 — Normalizador colapsa múltiples casas en una fila sin conservar identidad de book (P1)
En `backend/app/ingest/odds_api.py::OddsApi._normalize`, los mercados se recorren por bookmaker, pero la salida agrega filas de distintas casas. Para h2h selecciona máximos independientes de home/away/draw; esos precios pueden proceder de casas diferentes y formar una combinación sintética que ninguna casa ofrece. Para spreads/totals usa la mediana de línea y promedia precios solo de filas exactamente iguales a esa línea. El output conserva `n_books`, no los IDs/nombres de las casas ni observaciones individuales.

**Impacto:** un precio promedio o una combinación de mejores precios multi-book no puede atribuirse a una casa concreta. No usarlo para afirmar que una apuesta estaba disponible a ese precio. Separar consensus/fair-market de executable best-price y preservar el book por outcome.

### A20 — Timestamp agregado usa la observación más antigua del conjunto (P1)
El normalizador asigna `fetched_at=min(row[3])` para los rows usados en cada mercado. Esto es conservador para freshness, pero no indica qué timestamp corresponde a cada outcome/book. Al persistirse en un único `OddsSnap.fetched_at`, se pierde la temporalidad por observación.

### A21 — OddsSnap es un estado mutable, no un historial de snapshots (P1)
`backend/app/models.py::OddsSnap` tiene unique constraint `(match_id, market)`; `upsert_odds` actualiza esa fila in-place y solo evita retroceder si llega una respuesta con timestamp anterior. No conserva versión anterior, book, outcome identity ni un ID referenciable por Prediction. La protección contra respuestas retrasadas es útil, pero no es trazabilidad histórica.

### A22 — Writer versionado de proveedor solo solicita spreads en The Odds API (P1)
`backend/app/providers/odds/the_odds_api.py::fetch` consulta `markets=spreads` y una región (EU para ligas no NBA, US para NBA). El adaptador normaliza esos resultados, mientras `OddsApi.upcoming` del flujo legacy puede pedir h2h, spreads y totals. Son superficies de ingestión con alcance distinto; no asumir que todos los mercados están presentes ni que el mismo contrato se usa en cada ruta.

### A23 — El ledger público de Python es spread-only y usa cuota supuesta (P1)
`scripts/ledger.py` declara `ODDS_ASSUMED=1.909`, construye la evaluación con esa cuota para ambos lados y registra `market='spread'`. La liquidación implementa spread con quarter-lines y push; no es liquidación universal de h2h, 1X2, totals o BTTS. La propia fuente de línea puede ser ESPN/Odds API/estimada, pero el precio se declara supuesto.

**Impacto:** resultados de este ledger no deben mezclarse con resultados de apuestas ejecutables a cuota real. Las unidades monetarias derivadas usan la cuota asumida, no el retorno realmente disponible. La CLV calculada allí es cambio de línea del spread, no CLV de precio/cuota.

### A24 — Liquidación del ledger resuelve discrepancia por marcador, pero la identidad del fixture depende de matching de nombres/fecha (P2)
`finals_for` compara equipos con `same()` (normalización textual y coincidencia por último token) y fecha dentro de 36 horas; consulta varias fuentes y marca disputado si los marcadores discrepan. Esto es una salvaguarda positiva, pero no usa fixture ID canónico en todas las fuentes y puede necesitar revisión en equipos con nombres similares, sedes neutrales o partidos reprogramados.

### A25 — Ledger v2 es un segundo registro de sellos, no settlement completo independiente (P2)
`scripts/ledger_v2.js` consume entradas de ledger Python, sella decisiones pregame usando `docs/top5.js`, y su cabecera declara límite de handicap; no reemplaza el ledger Python ni aporta cuotas históricas verificadas. Sus tests prueban idempotencia y resumen, pero la base de entrada conserva limitaciones del ledger v1.

## 16. Contrato canónico de mercado — borrador verificable

### Identidad mínima de observación
Cada observación debe poder reconstruirse con: `provider`, `bookmaker_id` (o `consensus_id` explícito), `event_id` canónico, `market_type`, `period`, `participant/outcome`, `line` y convención/signo, `odds_decimal`, `observed_at`, `received_at`, `timezone`, `raw_payload_hash`, `normalizer_version`. No inventar bookmaker si el feed entrega consenso.

### Semántica por mercado
| Mercado | Outcomes | Línea | Settlement requerido |
|---|---|---|---|
| Soccer 1X2 | home, draw, away | null | 3-way: victoria local/empate/visitante; empate no se asigna a away |
| Soccer totals | over, under | goles | entero: push; cuarto: half-win/half-loss; medio: win/loss |
| Soccer Asian handicap | home, away | línea firmada por lado | split quarter-line, push y medias liquidaciones |
| NBA spread | home, away | margen/puntos, convención documentada | win/loss/push; revisar OT y reglas book |
| NBA total | over, under | puntos | win/loss/push; OT según mercado/book |
| Moneyline | home/away; draw solo en 3-way | null | distinguir 2-way de 3-way; NBA moneyline 2-way no admite draw |

### Invariantes de aceptación
- La predicción referencia exactamente la observación o consensus snapshot que alimentó sus probabilidades y edge.
- La línea de Prediction, Odds y settlement coincide en unidad, periodo, signo y reglas.
- Todas las odds decimales son finitas y mayores que 1; timestamps timezone-aware, no futuros, pregame y dentro del TTL.
- Para 1X2 se requieren tres outcomes coherentes o el mercado queda no disponible; nunca inferir draw desde away.
- Precio ejecutable y consenso de mercado se representan como tipos distintos; no mezclar best-price multi-book con fair probability sin metodología explícita.
- Settlement se basa en fixture/event ID y reglas de mercado/versiones; discrepancias quedan disputadas y no cuentan como ganadas/perdidas.
- CLV compara misma casa (si aplica), mercado, outcome, línea y precio en timestamps definidos; line movement y price CLV son métricas distintas.

**Próximo paso técnico:** localizar las funciones de transformación de `NormalizedMatch` en registry/cache y añadir tests aislados al normalizador: bookmaker mismatch, línea divergente, draw ausente, timestamp inválido/futuro, odds inválidas, y preservación de identidad. No cambiar el schema todavía; primero aprobar el contrato y demostrar compatibilidad.

**Límites:** inspección estática de los archivos y tests existentes; no se ejecutaron tests ni se consumieron proveedores/créditos. Sin cambios runtime, schema, migraciones ni datos.


## 17. Auditoría del registry, caché y NormalizedMatch (31-12-2026)

### A26 — El fallback de odds-api.io puede devolver calendario vacío como éxito (P1)
`backend/app/providers/odds/odds_api_io.py::fetch/normalize` solo consulta /events y construye NormalizedMatch con markets={}. El propio módulo documenta que el esquema de /odds no está verificado y que aún no se obtienen cuotas. Sin embargo, el proveedor está registrado inmediatamente después de TheOddsApi en providers/__init__.py. ProviderRegistry.call considera exitosa cualquier respuesta normalizada sin validar que tenga mercados utilizables y la guarda en caché.

**Impacto:** si falla el primario, el secundario puede devolver eventos sin precios y detener el fallback/cachear un resultado vacío durante el TTL. Esto no es respaldo funcional de cuotas. El pipeline puede ignorar esos eventos sin generar una excepción que active otro proveedor.

### A27 — El hit de caché pierde el tipo NormalizedMatch (P1)
ProviderRegistry._plain serializa NormalizedMatch como dict; _enc/_dec restauran datetimes, pero call devuelve el contenido decodificado directamente. Por tanto, el primer resultado del proveedor puede contener instancias NormalizedMatch, mientras el hit posterior contiene dicts. El consumidor backend/app/engine/pipeline.py trata los eventos como mappings, por lo que la ruta actual puede tolerarlo, pero el contrato de CallResult.data no es estable ni conserva el tipo declarado por la capa base.

**Impacto:** consumidores que dependan de atributos/métodos de NormalizedMatch pueden comportarse distinto entre cache miss y hit. Formalizar un DTO serializado o reconstruir el tipo al leer caché y probar paridad de ambos caminos.

### A28 — El registry no valida semántica de respuesta antes de marcar provider_ok (P1)
ProviderRegistry.call acepta cualquier retorno de p.get, incluyendo lista vacía o eventos sin mercados, marca la fuente como saludable y escribe la respuesta en caché. No existe validación genérica de completitud por categoría/mercado ni una política que diferencie no events, unsupported, no odds y provider failure.

**Impacto:** el fallback solo se activa ante excepción, no ante respuesta estructuralmente válida pero inútil para la tarea. Definir validadores por categoría y requisitos mínimos específicos de Soccer/NBA sin convertir una ausencia legítima de eventos en error.

### A29 — Clave de caché no incluye versión de normalizador ni contrato (P2)
ProviderRegistry._key construye la clave con categoría y str() de parámetros ordenados. No incorpora versión de normalizador, contrato de datos ni configuración de proveedores. La entrada conserva el nombre del proveedor en el payload, pero una actualización del normalizador o del orden/alcance de proveedores puede reutilizar datos previamente normalizados hasta expirar TTL. Además, la codificación por concatenación de k=value no escapa separadores en valores.

**Impacto:** riesgo de colisión/compatibilidad y de servir objetos producidos por una versión antigua bajo el contrato nuevo. Usar serialización canónica y namespace/version explícitos; no purgar ni reescribir caché en esta auditoría.

### A30 — El test de registry cubre orden y TTL, pero no contrato de odds (P1)
backend/tests/test_v2.py::RegistryTests cubre proveedor primario, fallback ante excepción, cache hit, roundtrip datetime, TTL y proveedor sin clave. backend/app/engine/test_pipeline.py cubre uso del registry, región/mercado solicitado por TheOddsApi, antigüedad y línea de spread en un fixture simulado. No se observaron pruebas de: secundario sin mercados que se declara éxito; cache miss/hit con equivalencia de tipo; líneas/outcomes divergentes entre casas; bookmaker identity; invalid odds; timestamp futuro/naive; 1X2 sin draw; ni separación consenso/precio ejecutable.

**Impacto:** la suite existente prueba mecánica general de fallback y algunos casos del pipeline, pero no cierra invariantes semánticos del contrato canónico. Las pruebas nuevas deben ser offline, con fixtures sintéticos controlados, sin llamar APIs ni consumir créditos.

### A31 — El proveedor primario tiene side effect de consumo de crédito antes de confirmar respuesta (P2)
TheOddsApi.fetch llama a _spend(1) antes de ejecutar la petición HTTP de odds. La contabilidad puede registrar gasto incluso si la petición falla o devuelve error, según la semántica de spend_odds_credits; el flujo requiere revisar esa función y el contrato real de facturación antes de interpretar el ledger de créditos como consumo confirmado.

**Impacto:** no modificar el contador sin verificar semántica; distinguir créditos estimados/reservados de consumo confirmado por respuesta del proveedor.

**Decisión de esta ronda:** solo auditoría estática y documentación. No modificar registry, proveedores, cache, DTO ni tests runtime. No se ejecutaron tests ni se llamaron proveedores. El siguiente paso es diseñar validación de respuesta por categoría y pruebas offline de equivalencia cache miss/hit, fallback útil y mercados/outcomes, antes de tocar runtime.
