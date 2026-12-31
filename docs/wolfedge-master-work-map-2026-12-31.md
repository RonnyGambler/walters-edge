# WolfEdge — mapa maestro de trabajo y control de ejecución
**Corte:** 31 de diciembre de 2026  
**Repositorio:** `RonnyGambler/walters-edge`  
**Rama de trabajo:** `staging/p0-security`  
**PR:** #6 — abierto, draft, no fusionado; GitHub informa `mergeable=false`  
**HEAD de staging verificado en esta actualización:** `e1ad7f2d302faab1e4f78548c5cb03bdd1633332`

Este documento es el índice de continuidad del trabajo. Debe actualizarse al cerrar cada bloque, cada hallazgo material y cada commit. El estado de CI se registra por SHA exacto; nunca se extrapola desde un commit anterior.

## 1. Reglas permanentes
- Todo trabajo de desarrollo se realiza en `staging/p0-security`. No modificar `main`.
- No fusionar PR #6 ni desplegar sin autorización específica de cierre/release.
- No activar modelos, calibradores, stakes ni rutas shadow en producción.
- No ejecutar backfills ni consumir presupuesto/créditos de proveedores deportivos sin autorización específica.
- No afirmar rentabilidad, edge real, calibración válida ni métricas OOS sin evidencia reproducible.
- No sobrescribir ni reescribir historia del ledger. Preservar los registros existentes y documentar cualquier reconciliación.
- Prioridad de desarrollo: Soccer y Basketball/NBA. NFL, MLB y NHL siguen en el alcance/roadmap futuro.
- Motores por deporte; ninguna fórmula universal por conveniencia.
- Backend como autoridad matemática. Frontend solo representa salidas autorizadas.
- Cada cambio de código: inspección de diff, pruebas de regresión, pruebas específicas, CI por SHA y revisión de impacto.

## 2. Estado ejecutivo
| Bloque | Estado | Criterio de salida |
|---|---|---|
| 0. Continuidad y baseline | En curso | HEAD/PR/CI/diff registrados; inventario de archivos y consumidores confirmado |
| A. Autoridad matemática | En curso — auditoría | Contrato canónico, productores/consumidores mapeados, unidades y semántica cerradas, pruebas de paridad |
| B. Ratings y temporalidad | Pendiente | Una ruta reproducible as-of por deporte, versión/procedencia y sin leakage |
| C. Mercados y liquidación | Pendiente | Cuotas observadas, no-vig, signo/línea y liquidación correcta por tipo de mercado |
| D. Validación OOS/CLV | Pendiente | Evaluación rolling-origin, baselines, calibración y CLV reproducibles; holdout protegido |
| E. Integración controlada | Bloqueado | Auditoría final, CI verde en HEAD exacto, review y aprobación explícita |

## 3. Mapa técnico de autoridad matemática (inventario inicial)
| Capa | Ruta / módulo | Rol observado | Riesgo / trabajo |
|---|---|---|---|
| Contrato | `backend/app/analysis_contract.py` | Valida envelope `analysis.v1` | Validador no equivale a productor/autoridad |
| Ratings core | `backend/app/engine/walters_core.py` | Funciones modernas WaltersCore | Verificar productores y consumidores reales |
| Ratings legacy | `backend/app/engine/walters.py` | `WaltersEngine`, config y escala | Ruta legacy aún invocada por pipeline |
| Pipeline | `backend/app/pipeline.py::recompute_ratings` | Produce ratings con `ENGINE.power_ratings` | No asumir que core gobierna producción |
| Calibración | `backend/app/engine/calibration.py` | Platt, no-vig, edge y guardrails | Identidad de motor/versionado debe corresponder al productor real |
| Top 5 API | `backend/app/api/top5.py` | Construye candidatos desde `Prediction`, llama `Top5Selector` | Consumidor de valores legacy; auditar procedencia, cuota y frescura |
| Top 5 selector | `backend/app/engine/top5.py` | Ranking/selección | Confirmar semántica de Delta, Edge, confidence y stake |
| Frontend/legacy | `docs/top5.js` | Lógica de presentación/cálculos históricos | Evitar recálculo de probabilidad/EV/stake y cuota sintética |
| Contrato SOC | `backend/app/engine/soccer_analysis_adapter.py` y `soccer_analysis_evidence.py` | Adaptador/evidencia shadow | Mantener separado de producción; revisar cobertura/temporalidad |
| Contrato NBA | módulos NBA shadow | Motor/observaciones experimentales | No convertir MAE/RMSE en probabilidad de ganador sin modelo validado |

Este inventario es inicial y no exhaustivo. Antes de modificar código se debe buscar todos los productores, escrituras de `Prediction`, `ShadowPrediction`, ratings, probabilidades, edge, EV, units y lectores UI/API.

## 4. Plan de ejecución detallado

### Bloque 0 — baseline y mapa de dependencias
1. Revalidar branch HEAD, PR #6, base SHA, mergeability, status checks y workflow runs.
2. Comparar el HEAD actual con el último baseline revisado; revisar commits y diffs desde el corte previo.
3. Buscar todas las referencias a `prob_model`, `prob_market`, `edge_pct`, `delta`, `units`, `confidence`, `ev`, `power_ratings`, `probability_from_delta`, `apply_platt`, `no_vig_probs` y `Top5Selector`.
4. Construir grafo productor → persistencia → API/selector → UI → ledger/evaluación.
**Salida:** matriz completa de autoridad y contradicciones, con evidencia de archivo/función.

### Bloque A — autoridad matemática
1. Definir semántica/unidad de cada campo: rating, Delta, probabilidad raw, probabilidad calibrada, probabilidad de mercado no-vig, edge, EV, confianza, incertidumbre y stake.
2. Definir identidad de predicción: deporte, motor/familia/versión, mercado, selección, línea, cutoff, timestamp, datos/procedencia, calibrador/versionado y estado de evaluación.
3. Distinguir contratos por mercado: 1X2, moneyline, spread, total y mercados asiáticos; no reutilizar supuestos binarios donde no aplican.
4. Establecer reglas fail-closed: cuota sintética/missing/stale, modelo no validado, identidad incierta, cobertura incompleta o temporalidad inválida no pueden producir edge/EV/stake operativo.
5. Unificar selección Top 5 en backend; retirar cálculos duplicados del frontend sin romper compatibilidad ni historial.
6. Añadir pruebas de paridad backend/UI, límites, unidades, NaN/Inf, cuota ausente/sintética/stale y abstención.
**Salida:** una fuente de decisión autorizada y consumidores que no recalculen.

### Bloque B — ratings
1. Auditar productor operativo y todos los consumidores de ratings.
2. Especificar cálculo `as_of`, ventanas, EWMA/decay, localía, fuerza de calendario y contracción con parámetros por deporte.
3. Persistir/reconstruir versión, cutoff, número de observaciones, temporada, fuente y configuración.
4. Probar invariancia temporal, reproducibilidad y ausencia de información futura.
5. Migrar progresivamente desde legacy solo después de pruebas de equivalencia y diferencias explicadas.
**Salida:** rating reproducible por fecha y deporte, con incertidumbre/procedencia.

### Bloque C — mercados
1. Auditar mapeo de selección, signo de spread, lado home/away, línea y cuota.
2. Calcular probabilidades no-vig con outcomes completos y reglas explícitas.
3. Modelar win/half-win/push/half-loss/loss y void por mercado.
4. Separar edge de probabilidad, EV de edge y EV de payout/settlement.
5. Probar líneas enteras, medias, asiáticas, cambios de línea y datos inválidos.
**Salida:** cálculo de mercado y liquidación coherentes, sin supuestos sintéticos.

### Bloque D — validación
1. SOC: Brier/Log Loss multicategoría y calibración por mercado.
2. NBA: MAE/RMSE/bias para puntos/margen/total; probabilidades solo si se desarrolla/evalúa el modelo correspondiente.
3. Rolling-origin temporal, baselines definidos ex ante, train/calibration/test separados y holdout bloqueado.
4. CLV con misma casa, mercado, selección, línea y timestamps comparables.
5. Registrar abstenciones y universo elegible; estimar incertidumbre por bootstrap temporal o método justificado.
6. No activar calibradores/modelos por cumplir mínimos de filas solamente.
**Salida:** evidencia OOS reproducible; si es insuficiente, mantener shadow/abstención.

### Bloque E — revisión e integración
- Revisar diff completo, migraciones, compatibilidad y seguridad.
- Exigir CI verde para el SHA exacto y pruebas PostgreSQL relevantes.
- Documentar riesgos pendientes y rollback.
- Mantener PR #6 draft hasta aprobación explícita de integración.
- No desplegar ni activar por el mero hecho de completar CI.

## 5. Registro de ejecución
| Fecha | Actividad | Resultado | Commit/artefacto | CI |
|---|---|---|---|---|
| 2026-12-31 | Baseline inicial y lectura de contrato, pipeline, motores, calibración y Top 5 | Confirmada divergencia entre pipeline legacy y WaltersCore; contrato analysis.v1 es validador; Top 5 consume Prediction | HEAD `2d8ac02488f89c6ff4de2406224b17d01d127aff` | Sin checks/runs confirmados para este HEAD en la revisión inicial |
| 2026-12-31 | Creación del mapa maestro | Documento de continuidad y criterios | Este documento | Documentación; no implica ejecución de CI |

## 6. Riesgos abiertos prioritarios
- No hay una autoridad única de extremo a extremo demostrada.
- `pipeline.py` sigue produciendo ratings vía ruta legacy.
- Los consumidores pueden mezclar Delta, edge y probabilidad de distintas procedencias/versiones.
- El versionado genérico de calibración puede no identificar con precisión los motores específicos SOC/NBA.
- El Top 5 depende de `Prediction` legacy y debe auditarse antes de migrar.
- Los cálculos frontend/legacy pueden duplicar probabilidad, EV o stake.
- No existe evidencia OOS suficiente para afirmar ventaja real.
- NBA crosswalk/venue y evidencia individual siguen siendo gates separados.
- CI debe comprobarse por SHA exacto; el historial de éxitos anteriores no basta.

## 7. Formato obligatorio de cada actualización
Cada actualización debe registrar:
- Fecha/hora UTC y SHA exacto de HEAD.
- Archivos/funciones inspeccionados o modificados.
- Hallazgo y severidad (P0/P1/P2).
- Decisión tomada y justificación.
- Pruebas ejecutadas y resultados exactos; distinguir local, CI y no ejecutadas.
- Impacto en SOC, NBA y otros deportes.
- Riesgo residual, rollback y siguiente tarea.
- Confirmación explícita de que no se tocó main, merge, deploy, proveedores/backfills ni activación, salvo autorización y evidencia específica.

## 8. Definición de terminado
WolfEdge no se considera matemáticamente consolidado hasta que:
1. Cada predicción tenga identidad, versión, cutoff, mercado y procedencia inequívocos.
2. Los consumidores lean una única decisión autorizada.
3. Los cálculos de mercado/settlement sean específicos y probados.
4. Las rutas temporales no tengan leakage.
5. La evaluación OOS sea reproducible, con baselines y holdout protegido.
6. La calibración y cualquier staking estén respaldados por evidencia, no por mínimos técnicos.
7. La interfaz no presente como validado lo que solo es experimental o provisional.


## 9. Matriz detallada de autoridad matemática
La matriz de productores/consumidores y hallazgos iniciales del Bloque A está en [`docs/wolfedge-mathematical-authority-matrix-2026-12-31.md`](wolfedge-mathematical-authority-matrix-2026-12-31.md). Debe actualizarse conforme se complete el grafo de escritores y lectores.


## 10. Decisión de infraestructura futura — Cloudflare
Existe una decisión de arquitectura/roadmap de migrar WolfEdge a Cloudflare más adelante. **No es una tarea de esta fase ni autoriza cambios de infraestructura ahora.** Durante la consolidación:
- Mantener el diseño lo más portable posible y documentar dependencias actuales (runtime, tareas programadas, colas/pubsub, caché, almacenamiento, secretos, red y base de datos).
- Evitar acoplar nuevas funciones matemáticas o de dominio a servicios específicos del hosting actual.
- Separar contratos de aplicación de adaptadores de infraestructura; identificar equivalencias Cloudflare solo cuando se diseñe el plan de migración.
- No crear recursos, cambiar DNS, desplegar Workers/Pages, migrar base de datos ni consumir créditos Cloudflare en esta etapa.
- La futura migración requerirá inventario, arquitectura destino, seguridad, costes, plan de datos, pruebas de paridad, rollback y autorización de release específica.



## 11. Ejecución ampliada — grafo de autoridad y Top5 (31-12-2026)

**Artefacto actualizado:** [Matriz de autoridad matemática](wolfedge-mathematical-authority-matrix-2026-12-31.md), secciones 12–14.

**Hallazgos cerrados en esta ronda:**
- A13: precisión del gate de frescura; Prediction tiene límite duro, OddsSnap carece de gate independiente en Top5.
- A14: el selector de precio no resuelve draw y no comprueba compatibilidad de línea.
- A15: Combinada reutiliza el pool de Top5 y hereda su procedencia de datos.
- A16: existe abstención, pero el filtro final de unidades puede dejar huecos sin rellenar desde el pool restante.
- A17: ShadowPrediction dispone de writer inmutable/idempotente, separado de la fuente consumida por Top5.
- A18: el writer versionado valida odds y stake, pero no persiste identidad suficiente del snapshot para enlazarlo con Top5.

**Decisión:** no cambiar runtime ni esquema todavía. Primero definir snapshot/market identity y pruebas de paridad; conservar validaciones actuales de odds, cutoff, calibración, stake y shadow.

**Próximo tramo:** inspeccionar normalizadores de Odds API/API-Football, settlement, serializers y todos los consumidores UI/ledger; después redactar ejemplos válidos/ inválidos del contrato por spread, total, moneyline y 1X2. La migración futura a Cloudflare sigue siendo roadmap y no se inicia en esta fase.

**Pruebas:** no ejecutadas en esta ronda. CI debe verificarse contra el SHA exacto de la rama; los cambios de esta ronda son documentación solamente.


## 12. Ejecución — normalización de cuotas y liquidación (31-12-2026)

**Matriz ampliada:** secciones 15–16; hallazgos A19–A25 y borrador del contrato canónico.

**Resultados de auditoría:**
- La normalización mezcla bookmakers: h2h toma máximos por outcome potencialmente de casas diferentes; spreads/totals agregan precios de filas de la línea mediana. No se preserva identidad por casa/outcome.
- Timestamp agregado usa la observación más antigua, conservador pero insuficiente para reconstruir la temporalidad de cada selección.
- OddsSnap se actualiza in-place con unique (match_id, market); no hay historial referenciable por Prediction.
- El proveedor v2 TheOddsApi solicita spreads solamente; el flujo legacy puede pedir h2h/spreads/totals. No asumir paridad de cobertura.
- Ledger Python es spread-only, usa cuota supuesta 1.909 y liquida quarter-lines; no constituye evidencia de retorno real ni CLV de precio.
- Ledger v2 sella decisiones sobre el ledger Python y mantiene límite declarado de handicap.

**Decisión:** distinguir explícitamente precio ejecutable, consenso y precio supuesto. No modificar esquema ni runtime hasta definir identidad de snapshot y probar normalizadores/settlement.

**Contrato propuesto:** provider/book o consensus_id, event_id, market/period/outcome, línea/signo, cuota decimal, observed_at/received_at, raw hash y versión de normalizador; reglas de liquidación específicas por mercado.

**Siguiente tramo:** inspeccionar registry, cache y conversiones de NormalizedMatch; revisar tests del normalizador y diseñar pruebas de invariantes antes de cualquier migración. Mantener SOC/NBA prioritarios y los demás deportes en roadmap. Cloudflare sigue como migración futura.

**Verificación:** cambios solo documentales; no se ejecutaron tests/CI, no se llamaron proveedores ni se consumieron créditos.


## 13. Ejecución — registry, caché y NormalizedMatch (31-12-2026)

**Archivos inspeccionados en** staging/p0-security:
- backend/app/providers/base.py — DTO NormalizedMatch y contrato BaseProvider.
- backend/app/providers/registry.py — orden, fallback, TTL, serialización y claves de caché.
- backend/app/providers/odds/odds_api_io.py — proveedor secundario.
- backend/app/providers/odds/the_odds_api.py — proveedor primario.
- backend/app/providers/__init__.py — orden de registro.
- backend/app/engine/test_pipeline.py y backend/tests/test_v2.py — cobertura existente.

**Hallazgos nuevos A26–A31:**
- El proveedor secundario Odds-API.io solo obtiene eventos/calendario y normaliza markets={}; no constituye hoy un fallback real de cuotas. El registry puede aceptar y cachear ese resultado vacío como éxito.
- Cache miss puede devolver instancias NormalizedMatch, cache hit devuelve dicts decodificados: contrato de tipo no idéntico.
- Registry no valida utilidad semántica del resultado antes de marcar provider_ok y cachear; solo cae al siguiente proveedor ante excepción.
- Clave de caché no incluye versión de normalizador/contrato y concatena parámetros sin serialización canónica.
- Tests cubren fallback por excepción, TTL, roundtrip datetime y algunas reglas del pipeline; faltan invariantes semánticas de mercados, outcomes, casas, líneas, timestamps y paridad de caché.
- TheOddsApi contabiliza un crédito antes de la petición; queda pendiente verificar la semántica exacta del contador, sin consumir créditos en esta fase.

**Prioridad de corrección:** P1 para fallback no útil, validación semántica y consistencia DTO/cache. P2 para versionado/canonicalización de clave y semántica de contabilidad. No aplicar cambios runtime hasta definir validadores por categoría y tests offline.

**Pruebas:** no ejecutadas; solo inspección estática. No se hicieron peticiones a proveedores ni se consumieron créditos.
**Guardrails:** no se modificó main, no hubo merge/deploy, no se cambió infraestructura Cloudflare, no se tocaron datos, schema, migraciones, modelos, calibradores ni stakes.

**Siguiente tramo:** diseñar un contrato de respuesta tipado por categoría y un plan de pruebas offline que exija: fallback solo con datos utilizables, equivalencia cache miss/hit, TTL/version namespace, validación de odds/outcomes/líneas/timestamps y distinción entre calendario sin cuotas y fallo de proveedor. Después de revisar ese diseño, implementar cambios mínimos y tests en staging.


## 14. Diseño del contrato de proveedor y pruebas offline (31-12-2026)

Se creó `docs/provider-response-contract-and-offline-test-plan-2026-12-31.md` (commit `a6d183c63c9ede3c5fd5a5d01986ad67e6d09696`).

El diseño introduce seis estados explícitos: `ok`, `empty`, `unsupported`, `incomplete`, `invalid` y `error`; define un envelope tipado/versionado; separa calendario de odds; fija invariantes de identidad, bookmaker, outcome, línea y temporalidad; exige equivalencia cache miss/hit; y especifica pruebas offline para fallback, DTO, claves de caché, mercados y contabilidad de créditos.

**Decisión:** no se modificó runtime ni tests en esta fase. La implementación requiere validar compatibilidad con consumidores legacy y empezar con validadores puros y pruebas unitarias, sin llamadas de red ni gasto de créditos.



## 15. Implementación inicial — validación de respuestas y paridad de caché (31-12-2026)

**Baseline reconciliado:** PR #6 confirma que la rama `staging/p0-security` tenía HEAD `79a4e6bdc00edd59268b8d4ce59aeb5115b8c395`. Los commits de actualización de datos vistos en el historial general pertenecían a otra referencia; no se usaron como base de staging.

**Archivos modificados:**
- `backend/app/providers/registry.py`
- `backend/tests/test_v2.py`

**Implementación:**
- Se añade clasificación interna de respuesta para la categoría `odds`: `empty`, `invalid`, `incomplete` u `ok`, sin cambiar la interfaz pública `CallResult`.
- Una respuesta odds debe ser una lista de `NormalizedMatch` y cada evento debe contener un diccionario `markets` no vacío. Las respuestas vacías, calendarios sin mercados y formas no reconocidas se rechazan antes de marcar al proveedor como healthy o escribir caché; el registry continúa con el siguiente proveedor.
- Las entradas de caché con DTO `NormalizedMatch` se reconstruyen a la clase original desde su forma serializada histórica, conservando compatibilidad con datos ya guardados.
- Las respuestas en caché se validan tanto en el hit inicial como en el fallback posterior a errores. Una entrada vacía/incompleta no se devuelve como respuesta válida.
- Se mantiene sin cambios el comportamiento de categorías distintas de odds, salvo el rechazo general de respuestas `None`/lista vacía.

**Pruebas añadidas/ajustadas en `test_v2.py`:**
- Paridad del tipo `NormalizedMatch` tras cache miss/cache hit y recuperación desde caché tras fallos.
- Fallback cuando el proveedor primario devuelve lista vacía.
- Fallback cuando el primario devuelve eventos sin mercados; confirma que no se cachea como éxito.
- Rechazo de una entrada de caché fresca pero incompleta.

**Commits de implementación:**
- `d36d37ed1ca445b380546bea7c2ceb82df172bb5` — registry.
- `430024e28a865b48e70d8f07ba30afe57b23a75f` — pruebas.
- `a038b0d66d594421b87bf268acd041b222ccc865` — corrección de logging para distinguir caché inutilizable de caché vencida.

**Verificación:** diff de los tres commits inspeccionado. No se ejecutaron pruebas localmente. Las consultas de GitHub Actions para el SHA `a038b0d66d594421b87bf268acd041b222ccc865` devolvieron cero ejecuciones tanto para eventos push como pull_request; por tanto, no se afirma que CI haya corrido ni que los tests pasaran. El HEAD de PR se confirmó en `a038b0d66d594421b87bf268acd041b222ccc865`, abierto/draft/no fusionado/mergeable=false antes de esta actualización documental.

**Límites deliberados:** esta primera validación solo comprueba que exista estructura de mercados no vacía. Todavía no valida cuotas decimales, outcomes completos, bookmaker/consensus identity, línea, timestamps ni freshness por selección. No cambia el proveedor Odds-API.io ni inventa mercados. La clave de caché tampoco ha sido versionada/canonicalizada todavía.

**Guardrails:** no se modificó `main`; no hubo merge, deploy, backfill ni llamadas a proveedores deportivos; no se consumieron créditos; no hubo cambios de schema/migraciones, modelos, calibradores ni stakes. La migración Cloudflare permanece futura y fuera de alcance inmediato.


**Actualización de cierre documental:** el plan de contrato de proveedores ahora distingue diseño de implementación parcial. Commit `9c66c3b43c2a74093878ed6ea61ac068b83657d4` actualizó el estado; `c9585ae4de72b38cda4839d9d5067a1cc708142e` solo ajustó formato del import de pruebas. Se volvió a comprobar PR #6: HEAD `c9585ae4de72b38cda4839d9d5067a1cc708142e`, abierto/draft/no fusionado/mergeable=false. Para este SHA GitHub informa cero workflow runs (push y pull_request) y cero status checks. No se declara validación CI.


## 16. Validación semántica P0 de cuotas (31-12-2026)

**Archivos modificados:**
- `backend/app/providers/registry.py`
- `backend/tests/test_v2.py`

**Implementación añadida:**
- Validador numérico de precios decimales: finitos, no booleanos y > 1.0.
- Líneas spread/totals numéricas y finitas.
- `n_books` entero positivo.
- Timestamp de mercado timezone-aware, no futuro y con edad dentro del TTL configurado.
- Timestamp de kickoff timezone-aware.
- Solo se aceptan los mercados normalizados `spread`, `totals`, `h2h`; otros se clasifican unsupported.
- Soccer `h2h` requiere cuota draw; NBA no hereda esa regla.
- La validación usa params y TTL también en caché inicial y caché de fallback.

**Pruebas añadidas:** precios 1.0, cero, negativos, NaN, infinito, booleano y string; timestamp futuro; precio de mercado vencido; Soccer h2h sin empate. Los fixtures ahora representan `n_books` y `fetched_at`.

**Commits del tramo:**
- `95ee2d1b459c5082bb7f1cd9227bf2f3be644607` — validador semántico inicial.
- `eaa0abe77fc00b26409ce00cc4fe28bef08fdae1` — limpieza de timestamps.
- `bac19c48011dd19a39fd7158e1bd480a95d3e31b` — tests de precios y timestamps.
- `aa744f652d885919a1abb30aa13a6886be473ed6` — TTL de timestamp de mercado.
- `c66f49ab724bb4df5ec5273ef3ff0484c6d44ca7` — test de cuotas vencidas y fixture UTC actual.
- `fd2160e9c957a7b596604b5c574ec16ad3b5c391` — actualización del contrato/plan de pruebas.

**Verificación:** se inspeccionaron los archivos en el SHA de staging. Se intentó clonar para ejecutar `python -m unittest tests.test_v2`, pero la resolución de `github.com` falló en el entorno; no se ejecutaron pruebas. La semántica de la caché de fallback fue revisada para propagar params y TTL. Falta comprobar CI contra el SHA final.

**Riesgos pendientes:** bookmaker identity y outcomes por bookmaker no existen en el DTO agregado; aún no se puede probar que los precios home/away/draw pertenezcan al mismo book/snapshot. Tampoco se valida settlement, periodos, selección/market IDs, consistencia de líneas alternativas o calibración. El validador actual es un gate estructural de cuotas, no una certificación de precio ejecutable ni una autoridad de liquidación.


## 17. Preservación de observaciones de cuotas por bookmaker (31-12-2026)

**Baseline de código auditado:** `61d681acf3af8335e237e7662e02372d5cf9edfd`.

**Hallazgo:** `OddsApi._normalize` agrega observaciones por mercado y pierde bookmaker/outcome-level identity. Spread/totals promedian filas de la línea mediana; H2H toma máximos independientes por outcome, potencialmente de casas distintas. `NormalizedMatch`, caché y `OddsSnap` conservan únicamente datos agregados. El precio agregado no puede presentarse como ejecutable ni enlazarse de forma inequívoca a una Prediction.

**Consumidores revisados:** `NormalizedMatch`, registry/cache, adaptadores TheOddsApi y OddsApiIo, `pipeline.ingest_odds`, `OddsSnap`, views y Top5 API. Se confirmó que cambiar el shape legacy sería disruptivo.

**Artefacto:** `docs/odds-observation-preservation-design-2026-12-31.md` (commit `2873b2b61d9a15d68092b051d3425178a9b8a4bc`). El plan de contrato se amplió en commit `972dbd874816532980858bf93e5d185fff19d520`.

**Decisión:** diseño aditivo propuesto: lista opcional de observaciones inmutables en NormalizedMatch, conservando los mercados agregados legacy; separar ConsensusMarketView de ExecutableQuote; agrupar outcomes solo si comparten bookmaker, mercado, periodo, línea y snapshot. No modificar runtime/schema/ORM todavía. Persistencia append-only, enlace exacto Prediction→observation y migración requieren diseño y pruebas independientes.

**Próximo paso:** terminar inventario de serializadores y consumidores; implementar DTO y normalizador puro offline con tests de no mezcla de books/outcomes/líneas/snapshots y compatibilidad cache miss/hit/DTO histórico. Solo después evaluar persistencia.

**Verificación y guardrails:** PR #6 HEAD auditado `61d681a...`, abierto/draft/no fusionado/mergeable=false. Cero runs push/pull_request y cero status checks para ese SHA; tests no ejecutados. No main, merge, deploy, provider calls, backfills, créditos, schema, modelos, stakes ni Cloudflare fueron tocados.


## 18. DTO de observaciones de cuotas — implementación inicial (31-12-2026)

**Implementado en staging:** `OddsObservation` inmutable; `NormalizedMatch.observations` aditivo y default vacío; extracción outcome-level en `OddsApi._normalize`; conversión tipada en `TheOddsApi.normalize`; round-trip anidado en ProviderRegistry/cache; validación de precio y timestamps. Cada observación preserva provider/event, bookmaker key/title, market, outcome, line, decimal odds, observed_at, received_at, raw hash y normalizer version. Periodo se marca `provider_default` y no se infiere.

**Tests añadidos:** `backend/tests/test_odds_observations.py` (books/outcomes, spread/totals lines, hash/timestamps y DTO) y prueba de round-trip cache en `backend/tests/test_v2.py`.

**No implementado:** persistencia append-only, snapshot ID independiente, vista de consenso/ejecutable, enlace a Prediction/Top5, settlement, ni migración. El runtime tradicional sigue consumiendo los mercados agregados de OddsSnap; por tanto el defecto de ejecutabilidad del agregado legacy no queda resuelto por completo. No se cambió el comportamiento de selección/stake.

**Validación:** cambios estáticos comprometidos; no se han ejecutado tests localmente. El resultado CI para el SHA final debe verificarse. No hubo llamadas a proveedor, gasto, backfill, schema, main, merge, deploy o Cloudflare.

**Cobertura de regresión añadida:** 7 tests offline escritos (4 para normalización bookmaker/outcome/line/hash/timestamps y DTO tipado; 3 para cache round-trip, DTO legacy y timestamp futuro). No ejecutados aún.


## 19. Agrupación ejecutable vs consenso — helper puro (31-12-2026)

**Implementado en staging:**
- `backend/app/providers/odds/observation_views.py`: `ExecutableMarket`, `ConsensusMarketView`, `build_executable_markets` y `legacy_consensus_view`.
- Identidad de grupo incluye provider/event/bookmaker/market/period/raw hash/observed_at/received_at/normalizer version.
- Reglas completas same-book/same-snapshot para 1X2, spread y totals; bookmaker desconocido, grupo incompleto, duplicados, línea no compatible y timestamp/hash distinto no forman precio ejecutable.
- Los agregados legacy quedan explícitamente tipados como `legacy_consensus`, `executable=False`.

**Pruebas escritas:** `backend/tests/test_observation_views.py`, 8 casos offline. Junto con la etapa DTO previa, se han escrito 16 pruebas nuevas en total (7 DTO/cache + 9 grouping). No se han ejecutado localmente ni hay resultado CI confirmado para el HEAD actual.

**No tocado:** Top5, Prediction, OddsSnap, pipeline, ORM/schema/migraciones, main, merge, deploy, proveedores, backfills, créditos, activación de modelos/stakes o infraestructura Cloudflare. El helper aún no se integra en runtime ni persiste observaciones; no se declara resuelto el consumo de cuotas legacy.

**Siguiente gate:** revisar diff/contrato y probar helper en CI; luego diseñar persistencia append-only e identidad exacta de snapshot antes de conectar cualquier Candidate/Prediction/Top5.


**Cierre de esta ronda:** HEAD verificado `010fd12a724fdc4f9976917fb67820b6cd14721c`. PR #6 sigue abierto/draft/no fusionado y `mergeable=false`. Para este SHA se consultaron eventos `push` y `pull_request`: 0 workflow runs en ambos; 0 status checks. Las 8 pruebas de grouping siguen siendo pruebas escritas, no ejecutadas. El helper también descarta precios no finitos/no decimales válidos, líneas no finitas y timestamps naive. No se modificó `main` ni se hizo merge/deploy.


## 20. Persistencia append-only de cuotas — contrato y gates (31-12-2026)

**Contrato documentado:** nuevo diseño en `docs/odds-append-only-persistence-design-2026-12-31.md`. Propone separar snapshots bookmaker/market de outcomes; clave de idempotencia basada en provider/event/bookmaker/market/period/observed_at/raw hash/normalizer version; fingerprint determinista por outcome/precio/línea; received_at queda fuera de idempotencia. El ledger canónico requiere bookmaker_key NOT NULL; identidad desconocida queda en cuarentena y no puede formar mercado ejecutable.

**Invariantes:** inserts idempotentes; payload distinto crea snapshot nuevo; nunca actualizar snapshot anterior; outcomes únicos por snapshot/outcome/line_key; precio decimal >1; cutoff estricto observed_at <= prediction_cutoff y TTL; no mezclar snapshots, casas, periodos ni líneas. FK y política restrictiva impiden borrado en cascada. Se propone conservar OddsSnap como proyección legacy/consenso hasta completar la integración.

**Hallazgo relevante:** el hash actual es del fragmento bookmaker+market completo, compartido por outcomes de ese fragmento; received_at se genera por respuesta y no debe formar parte de la clave de idempotencia. El proveedor no acredita periodos específicos, por lo que se conserva provider_default.

**Gates siguientes:** B modelo ORM + tests offline; C migración Alembic lineal; D escritor transaccional; E shadow persistence sin wiring Top5; F enlace exacto Prediction↔snapshot/selection/line/cutoff; G consumidores tras validación. Esta ronda solo documenta Gate A.

**Estado:** 0 modelos ORM, 0 migraciones, 0 escritores, 0 tablas y 0 wiring runtime nuevos. No provider calls/backfills/créditos. No tests de persistencia escritos o ejecutados. No tocar main/merge/deploy/Cloudflare.


**Ajuste de contrato:** The Odds API entrega los outcomes Home/Away como nombres reales de equipos. El helper ahora requiere home_name/away_name explícitos para convertirlos a home/away; sin crosswalk no construye mercado. Se añadió un noveno test offline. No existe aún mapping automático Match↔provider_event.


## 21. Gate B — ORM append-only de cuotas (31-12-2026)

**Baseline confirmado:** PR #6 HEAD previo al bloque `3161a82f1258b88de5113230564a723f3c4a2349`, rama `staging/p0-security`, PR abierto/draft/no fusionado/mergeable=false. La cadena Alembic real contiene revisiones lineales `0001`–`0020` (no detener el análisis en 0018). Alembic importa `app.models` en `env.py`; `db.init_db` también importa ese módulo antes de `create_all`.

**Código añadido:**
- `backend/app/models.py`: modelos `OddsMarketSnapshot` y `PersistedOddsObservation`; Numeric para precio/línea; bookmaker_key NOT NULL; clave única de snapshot; fingerprint y outcome+line_key únicos; FK RESTRICT; checks de identidad/precio e índices.
- `backend/tests/test_odds_ledger_models.py`: seis pruebas offline escritas para idempotencia, payload distinto, casas distintas, NULL line, líneas alternativas y rollback atómico.

**Restricción crítica:** el ORM no hace append-only por sí solo. No hay triggers ni migración para estas tablas en Gate B; Gate C debe añadir una revisión única posterior a 0020, con triggers UPDATE/DELETE para PostgreSQL y SQLite, y pruebas de ambos dialectos. No ejecutar migraciones en producción.

**Estado de validación:** 6 pruebas nuevas escritas, 0 ejecutadas localmente, CI aún pendiente de comprobar para el SHA final. No se modificó Prediction/OddsSnap/Top5/pipeline, no se conectó ingestion, no hubo proveedor/backfill/créditos, main/merge/deploy ni Cloudflare.


## 22. Gate C — migración append-only de cuotas (31-12-2026)

**Implementación añadida:**
- `backend/alembic/versions/0021_odds_append_only_storage.py`: revisión lineal posterior a `0020`; crea `odds_market_snapshots` y `odds_observations`, constraints e índices; PostgreSQL function+triggers y cuatro triggers SQLite; downgrade explícito.
- `backend/tests/test_odds_append_only_migration.py`: pruebas SQLite de upgrade real con Alembic Operations, índices/tablas/triggers, rechazo de UPDATE/DELETE en ambas tablas y downgrade.
- `backend/tests/test_odds_append_only_postgres.py`: prueba de integración PostgreSQL opcional y transaccional.
- `backend/app/models.py`: checks de longitud SHA256 alineados con la migración.
- `backend/tests/test_odds_ledger_models.py`: helper de fingerprint corregido para usar SHA256 de 64 caracteres.

**Guardrail:** migración escrita, no ejecutada sobre bases de datos reales. Tests escritos, no ejecutados ni confirmados por CI. No se creó writer ni se conectó ingestion; no se modificó Top5/Prediction/OddsSnap. La inmutabilidad sólo existirá en una base que haya aplicado 0021 correctamente. No hacer backfill ni llamadas a proveedores.



## 23. Gate D — escritor transaccional append-only (31-12-2026)

**Baseline:** PR #6 confirmó al inicio del bloque HEAD `707e942cbf0c1818843c073f259ea0e383757a4b` en `staging/p0-security`; PR abierto/draft/no fusionado/`mergeable=false`. Se revisaron DTO `OddsObservation`, `ExecutableMarket`, modelos ORM, migración 0021 y `SessionLocal/session_scope`. El encabezado de versiones anteriores de este mapa contiene un HEAD histórico; la referencia autoritativa de cada corte es el SHA confirmado en el registro de cierre más reciente.

**Código añadido:**
- `backend/app/providers/odds/persistence.py`: `persist_executable_market(session, market)`, validación fail-closed, fingerprint SHA-256, inserción snapshot+outcomes bajo SAVEPOINT, idempotencia y recuperación ante conflicto de identidad.
- `backend/tests/test_odds_persistence_writer.py`: siete pruebas offline escritas para lote atómico, idempotencia, payload distinto, separación de casas, bookmaker desconocido, outcome duplicado y conflicto de contenido.
- `docs/odds-append-only-persistence-design-2026-12-31.md`: Gate D y límites actualizados.

**Comportamiento/limitaciones:** el escritor no actualiza ni elimina filas; el llamador conserva control de commit/rollback exterior. Si una identidad existente tiene un conjunto de outcomes distinto o incompleto, falla cerrado. No se integró con registry, ingestion, OddsSnap, Prediction o Top5. No se aplicó migración 0021. La carrera concurrente real PostgreSQL y rollback inducido durante inserción de hijos aún requieren pruebas específicas.

**Validación y CI:** pruebas escritas, no ejecutadas. El estado de Actions/status checks debe consultarse para el SHA final; no se extrapola CI de commits anteriores.

**Guardrails:** no se modificó `main`, no hubo merge/deploy, llamadas a proveedores, backfills, gasto de créditos, activación de modelos/stakes ni cambios Cloudflare.

**Siguiente gate:** añadir pruebas de fallo SQL en inserción de hijos y concurrencia real (PostgreSQL opcional), inspeccionar el diff completo y verificar CI del SHA exacto. Después, Gate E sería shadow persistence aislada y sin conectar consumidores.


## 24. Gate D — pruebas de rollback y concurrencia añadidas (31-12-2026)

**Baseline de inicio:** HEAD `1b576ac8f314863e4235514d965fb18856332d38`, `staging/p0-security`; PR #6 abierto/draft/no fusionado/mergeable=false.

**Cambios:**
- `backend/app/providers/odds/persistence.py`: validación explícita de tipo string para `raw_payload_hash`; elimina import no utilizado.
- `backend/tests/test_odds_persistence_writer.py`: añade prueba de fallo SQL forzado durante inserción de outcomes y verifica rollback de snapshot padre + hijos; añade rechazo de hash no textual. Total: 9 pruebas offline.
- `backend/tests/test_odds_persistence_postgres.py`: añade una prueba de dos sesiones concurrentes con identidad idéntica. Usa schema temporal aislado, comprueba un snapshot y tres outcomes, y elimina el schema al finalizar.

**Validación:** pruebas escritas, no ejecutadas en este entorno. El caso PostgreSQL es opcional y requiere `DATABASE_URL` PostgreSQL; aún no se ha confirmado que CI lo ejecute. No declarar carrera concurrente ni atomicidad empíricamente demostradas hasta obtener resultados.

**Guardrails:** sin migración aplicada, sin DB compartida alterada, sin proveedor/backfill/créditos, sin integración ingestion/registry/OddsSnap/Prediction/Top5, sin main/merge/deploy ni cambios Cloudflare.

**Siguiente paso:** revisar el diff completo y ejecutar pruebas offline/CI con PostgreSQL en entorno aislado. Si pasan, cerrar Gate D y diseñar Gate E (shadow persistence aislada, sin consumidores).


### 31 Dec 2026 — Gate D idempotency regression follow-up

- Reconfirmed PR #6 is open, draft, unmerged and `mergeable=false`; current staging HEAD before this documentation update was `34ecba5aaa9c5bef9e6eb8b3d1064a3b629d905d`.
- Added a tenth offline writer regression test: `received_at` is excluded from snapshot identity. It persists the same observed payload with a later receipt timestamp and asserts that the original snapshot is reused, its original `received_at` remains unchanged, and row counts remain one snapshot/three outcomes.
- Test file commit: `34ecba5aaa9c5bef9e6eb8b3d1064a3b629d905d`.
- GitHub Actions workflow `Backend P0 tests`, run **53016142954 (#1223)**, was automatically queued for that exact code/test SHA. At the time of this update it is **queued**, not passed. The earlier exact-SHA workflow/status queries were made before the run appeared; the run URL is https://github.com/RonnyGambler/walters-edge/actions/runs/53016142954.
- Gate D remains unclosed until the workflow completes successfully, including the PostgreSQL concurrency test. No claim of local test execution is made.
- Current implementation count: 10 offline writer tests written, 1 optional PostgreSQL concurrency test written; all execution results remain pending.
- No migration was applied; no shared database was touched; no ingestion, OddsSnap, Prediction or Top5 wiring was added. No provider calls, backfills, credits, main changes, merge, deploy, model/stake activation or Cloudflare changes.


### 31 Dec 2026 — Gate D CI finding and correction; Gate E design

- Workflow **#1223 / run 53016142954** completed on code/test SHA `34ecba5aaa9c5bef9e6eb8b3d1064a3b629d905d`: **failure — 880 passed, 1 failed, 14 subtests passed**. Migration and ledger-validation steps passed; failure was isolated to the new SQLite test assertion comparing a timezone-naive SQLite round-trip timestamp with an aware UTC datetime. The underlying idempotency behavior and row-count assertions were not reported as failing.
- Corrected the test assertion to normalize SQLite's returned naive timestamp to UTC before comparison. Fix commit: `caca8b1eb1bffa3081b3454b5c7f7539b650a7f0`. This is a test portability correction; no production writer behavior changed.
- A new Gate E design document was added: `docs/odds-shadow-integration-gate-e-2026-12-31.md`. It specifies an isolated default-off shadow hook, transaction/error semantics, observability, reconciliation and mandatory tests. Gate E remains blocked until Gate D passes CI.
- At this update, no completed CI result for the corrected SHA `caca8b1eb1bffa3081b3454b5c7f7539b650a7f0` had yet been observed. Gate D remains open; no tests are claimed passed for that SHA.
- No runtime integration, schema change, migration application, shared DB write, provider call, backfill, credit spend, main modification, merge, deployment, live activation or Cloudflare work was performed.


## 25. Gate D validado y Gate E — primer adaptador shadow (31-12-2026)

**Gate D — CI:** workflow `Backend P0 tests` #1224 / run `53016824882` terminó `success` en SHA `caca8b1eb1bffa3081b3454b5c7f7539b650a7f0`. Se completaron PostgreSQL initialization, dependency installation, Alembic migrations, ledger validation y backend/ledger tests (incluida la prueba de concurrencia PostgreSQL). Esto valida Gate D en ese SHA exacto; no implica que el HEAD posterior esté validado.

**Gate E — cambios añadidos en staging:**
- `backend/app/config/settings.py`: bandera `odds_shadow_persistence_enabled=False`.
- `backend/app/providers/odds/shadow_persistence.py`: helper opt-in `persist_normalized_match_shadow`; construye mercados solo mediante `build_executable_markets`, usa SAVEPOINT por mercado, no hace commit, no llama proveedores y no modifica `NormalizedMatch.markets`.
- `backend/tests/test_odds_shadow_persistence.py`: cuatro tests escritos (flag-off, complete same-book snapshot, idempotencia y fallo DB aislado).
- Contadores: observations seen, executable markets, snapshots created/idempotent, unassigned observations y persistence errors; logs sin etiquetas métricas de alta cardinalidad.

**Límite importante:** el helper no está conectado a ProviderRegistry ni a la ruta de ingestión; no se ejecutó con datos reales. La bandera permanece default-off. No hay escrituras en DB compartida, migración aplicada, llamada a proveedor, backfill ni gasto de créditos. No se tocó Prediction/OddsSnap/Top5/Combinada, main, ni Cloudflare; no merge/deploy.

**Estado de pruebas:** cuatro pruebas nuevas escritas; ejecución CI para el SHA final pendiente de observar. Gate E no está cerrado. Próximo paso: verificar Actions para el SHA más reciente, corregir fallos de tests, y solo después evaluar si la ruta de aplicación tiene un Session y un lifecycle seguros para una invocación shadow controlada; no conectar el hook a ingestión todavía.


**CI de Gate E en curso al último sondeo:** workflow #1229 / run `53017538985` está ejecutándose; job `tests`, actualmente en `Install dependencies`, SHA de evento `1420af579d651edf0ff39390a859907d4f57d995`. Workflow #1228 / run `53017534871` también seguía en curso para el SHA `faf93642ae79985c7738a4c7ad700226b4056838`. No declarar Gate E verde hasta que finalice el run del test commit y se confirme el resultado.


## 26. Paridad de caché para observaciones de cuotas (31-12-2026)

- CI #1229 / run `53017538985`: `success`, **881 passed, 17 warnings, 14 subtests passed**. SHA ejecutado `1420af579d651edf0ff39390a859907d4f57d995`. Migraciones, validación del ledger y tests backend/PostgreSQL completados.
- Añadido `backend/tests/test_odds_cache_observation_roundtrip.py` (2 tests escritos): cache hit conserva DTO tipado, observaciones tipadas, igualdad de observaciones y agrupación ejecutable respecto a respuesta fresca; DTO legacy sin `observations` sigue decodificando con lista vacía.
- Commit de tests `556be7db740dfdca9c16c77183b1cefedc78d23f`; CI #1230 / run `53018140395` está encolado. No declarar las pruebas de paridad ejecutadas hasta confirmar resultado.
- No se modificó runtime en este tramo; no se conectó shadow al Registry/ingestión; flag sigue default-off; no se consultaron proveedores ni se tocaron DB compartidas.


## 27. Gate E — ciclo transaccional y aislamiento por mercado; Gate F — crosswalk (31-12-2026)

- Gate E amplió `backend/tests/test_odds_shadow_persistence.py` con dos regresiones: rollback externo elimina snapshot+observaciones; un fallo forzado en Book A no impide persistir Book B y no deja filas parciales de A.
- CI **#1231 / run 53018722712** completó `success` en SHA `351b17250a71b1171e848ebc6096a1f0f6bbbfe5`. PostgreSQL initialization, Alembic migrations, ledger validation y backend/ledger tests (incluida concurrencia PostgreSQL) finalizaron correctamente. Gate E cuenta ahora con seis pruebas offline de adaptador validadas por CI; el helper sigue aislado y default-off.
- Auditoría del flujo de identidad encontró que `ingest_odds()` usa el ID del proveedor como `Match.ext_id` al crear, pero `find_match()` puede reconciliar por equipos y kickoff ±14h; resultados Soccer pueden después adjuntar `fixture_id` de API-Football sin reemplazar el `ext_id` original. `Match.ext_id` no es, por tanto, una crosswalk universal ni demostrablemente namespaced por proveedor. No es seguro enlazar snapshots con Match mediante fuzzy matching o asumir igualdad de IDs.
- Nuevo diseño: `docs/odds-provider-event-match-crosswalk-gate-f-2026-12-31.md` (commit `a1120bc4e31e8aec6fa88615f04792b45a19b664`). Propone tabla de crosswalk provider/event→Match con identidad namespaced, evidencia de resolución, FK restrictiva, resolución fail-closed y secuencia F1–F6. Es diseño solamente: no se añadió ORM/migración/runtime ni se hicieron llamadas o backfills.
- Siguiente trabajo: inventariar para Soccer y NBA la procedencia real de IDs de evento y equipos, correcciones/reschedules y rutas de creación de Match; luego crear resolver puro offline. Migración y shadow mapping quedan bloqueados hasta que la evidencia de identidad sea demostrable.
- Guardrails: no se modificó `main`; PR #6 continúa draft/abierto/no fusionado/no mergeable; no deployment, proveedor, backfill, crédito, activación de modelos/stakes ni Cloudflare.


## 28. Gate F2.1 — endurecimiento del resolver de identidad (31-12-2026)

**HEAD de código/tests:** `f61ae245af615e3faa7402ceae488155271135dc`; el documento F2 se actualizó después en `2c3bf7e689ee3e927630a85b0a61d8a688390388`. PR #6 sigue abierto, draft, no fusionado y `mergeable=false`.

- Se endureció `backend/app/providers/odds/event_match_resolution.py`: valida el inventario completo de candidatos antes de buscar coincidencias; no ignora candidatos malformados.
- Rechaza IDs locales inválidos, deporte/liga vacíos, kickoff naive, IDs de equipo inválidos/iguales, neutralidad inválida, identidad provider/event parcial o vacía.
- IDs locales Match duplicados producen resultado ambiguo.
- Se añadieron tres regresiones a `backend/tests/test_provider_event_match_resolution.py`; total actual: **18 pruebas escritas**.
- Se inspeccionó `.github/workflows/backend-tests.yml`: workflow activo, filtros `backend/**` en push a `staging/p0-security` y pull_request. Sin embargo, la consulta inicial devolvió cero runs; posteriormente apareció workflow #1235 / run `53020536162` para ese SHA, actualmente `in_progress` y en la fase de inicialización PostgreSQL. No se conoce la demora inicial; no se atribuye a filtros ni permisos sin evidencia.
- **Validación:** 18 pruebas escritas; 0 ejecuciones locales confirmadas; workflow #1235 (`53020536162`) completado success para el SHA exacto: 901 passed, 17 warnings, 18 subtests passed; migraciones PostgreSQL y pruebas de concurrencia incluidas.
- **Impacto:** solo resolver puro y pruebas; sin ORM, migración, DB, ingestión, Prediction, Top5 o shadow wiring. SOC/NBA siguen dependiendo de mapeos canónicos de equipos verificados; no se infiere identidad por nombres.
- **Guardrails:** no se tocó main, no merge/deploy, no proveedor, backfill, créditos, activación de modelos/stakes ni infraestructura Cloudflare.
- **Siguiente gate:** conseguir una ejecución verificable de la suite para el SHA de código; después cerrar F2 y diseñar F3 únicamente con fuente de evidencia de team identity y política de correcciones/reschedules definida.
\n\n### Gate F2.1 — cierre CI (31-12-2026)\n\n- Workflow #1235 / run `53020536162` — **success** en código/tests SHA `f61ae245af615e3faa7402ceae488155271135dc`.\n- Resultado de suite: **901 passed, 17 warnings, 18 subtests passed**. Incluye PostgreSQL 16, migraciones y tests backend/ledger/concurrencia.\n- Los warnings son deprecations/adaptadores datetime; no hubo fallos.\n- Gate F2 validado para el SHA indicado. La documentación posterior es descendiente documental; no se confunde con nuevo código ejecutado.\n- F3 no debe crear todavía un event crosswalk ORM/migración hasta definir el contrato verificable de identidad provider-team, especialmente NBA; los IDs de equipos de proveedores distintos no son intercambiables.\n