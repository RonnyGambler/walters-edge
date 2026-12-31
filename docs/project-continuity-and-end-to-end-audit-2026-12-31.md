# WolfEdge — consolidación de decisiones y auditoría matemática end-to-end

**Fecha:** 31 de diciembre de 2026  
**Rama de destino:** `staging/p0-security`  
**PR:** #6 (draft, abierto, sin fusionar)  
**HEAD consultado:** `c558ad58f48bf633631deead5b07a0527a631078`  
**Naturaleza:** registro documental y auditoría estática. No constituye aprobación de merge, deployment, activación, backfill ni gasto de proveedores.

## 1. Propósito y trazabilidad de conversaciones

Este documento incorpora al expediente del proyecto la conversación estratégica del 31-12-2026, incluida la revisión de la conversación compartida de Claude:

- https://claude.ai/share/e0b3d117-3079-4194-ace6-620a3c65c379
- Repositorio: https://github.com/RonnyGambler/walters-edge
- Auditoría matemática de staging: `docs/p1-soccer-nba-formula-audit.md`
- Gates SOC/NBA: `docs/p1-soccer-nba-next-implementation-gates.md`
- Protocolo temporal: `docs/p1-rolling-origin-evaluation-protocol.md`

Se consolidaron los registros de conversaciones y decisiones recuperables de las series «Valoración de la página» y de las sesiones de configuración/investigación de Firecrawl y PostHog. No se dispone en este contexto del texto íntegro de todos los chats numerados; por tanto, este registro diferencia decisiones confirmadas de resúmenes recuperados y no afirma haber auditado transcripciones que no estuvieron disponibles. Debe ampliarse cuando se recuperen los chats faltantes.

## 2. Decisiones de producto y alcance

1. WolfEdge mantiene una arquitectura multideporte. Soccer y Basketball/NBA son las prioridades actuales de implementación y validación; NFL, MLB y NHL permanecen en el alcance futuro y no se consideran descartados.
2. El objetivo principal es demostrar capacidad predictiva y ventaja económica verificables, no maximizar el número de picks ni producir edges visualmente llamativos.
3. Se prioriza el núcleo cuantitativo sobre el rediseño visual/Webflow hasta cerrar la integridad, temporalidad y evaluación de SOC/NBA.
4. La abstención es una salida válida y preferible a una recomendación basada en datos insuficientes.
5. Las predicciones experimentales/shadow no se convierten en recomendaciones oficiales ni generan stakes.
6. Ninguna tasa de acierto, rentabilidad, edge OOS o superioridad de mercado se declara sin evidencia real, reproducible y fuera de muestra.

## 3. Restricciones operativas vigentes

- Trabajar únicamente en `staging/p0-security`.
- No modificar `main`.
- No fusionar ni cerrar PR #6.
- No desplegar ni activar modelos.
- No iniciar backfills ni descargar históricos reales sin autorización.
- No consumir créditos de proveedores deportivos sin autorización y presupuesto aprobado.
- No sobrescribir commits del usuario; inspeccionar primero los diffs y confirmar el HEAD actual.
- Mantener stake cero para los motores no aprobados.
- Toda futura ejecución OOS sobre datos reales requiere fuente/licencia, presupuesto, ventana, política de labels y autorización independientes.

## 4. Registro cronológico de decisiones y hallazgos recuperados

### 27 de diciembre — auditoría inicial

- El usuario autorizó auditar y mejorar el repositorio público `RonnyGambler/walters-edge`, inspirado en la disciplina cuantitativa de Billy Walters, Computer Group y Sierra Sports Consulting.
- Una revisión inicial identificó dos generaciones de motor (`walters.py` y `walters_core.py`), calibración compartida entre deportes, inconsistencias de unidades/escala, tratamiento incompleto de totales y ratings semanales sobrescribibles.
- Se reportaron 82/82 pruebas en una auditoría de ZIP de ese momento. Esa cifra pertenece a aquella revisión y no debe atribuirse al HEAD actual.
- Otros hallazgos iniciales: posible inversión del signo de spreads en un adaptador, validación de lesiones no específica por equipo, refresco NHL incompleto, xG de Soccer insuficientemente verificado, historial intradía incompleto y mezcla de Edge/Delta en ranking.
- Decisión: terminar el diagnóstico y las pruebas antes de modificar rutas operativas; conservar ratings, no-vig, Platt, Brier/Log Loss y controles as-of como fundamentos, pero separar modelos por deporte.

### 28 de diciembre — seguridad P0 y staging

- Se acordó trabajar en `staging/p0-security`, dejando `main` intacta.
- Se identificaron riesgos de WebSocket sin autenticación suficiente, operaciones PostgreSQL no serializadas y carreras de refresh-token.
- El PR #6 se mantuvo draft y sin merge. La rama de staging se convirtió en la única línea de trabajo autorizada.

### 29 de diciembre — continuidad, ledger y P1

- El usuario pidió revisar la continuidad completa del plan, decisiones, implementaciones y correcciones.
- Se documentó una divergencia considerable entre main y staging y se abordó la reconciliación del ledger mediante archivos de cuarentena y comparaciones por fila/hash.
- Se decidió no borrar duplicados ni reconciliar mediante sobrescritura silenciosa; preservar las entradas y dejar evidencia.
- Se mantuvieron bloqueados merge, deployment, backfills y gasto de APIs.
- P1 avanzó hacia motores shadow separados de SOC/NBA, lectores históricos as-of y evaluación offline. La evidencia OOS real seguía pendiente.

### 30 de diciembre — datos de jugadores y fuentes

- Se confirmó que no existía histórico individual completo de jugadores: los registros disponibles eran principalmente de equipos; `InjuryRec` no conservaba identidad estable de jugador ni snapshots históricos suficientes.
- `player_values.json` estaba vacío para SOC/NBA; por ello, el impacto de lesiones no podía presentarse como cuantificado.
- Se añadió metodología y normalización offline para datos de jugadores/lineups sin llamadas HTTP, escrituras de DB ni consumo de créditos.
- Se corrigió el cutoff temporal de lesiones para usar el kickoff objetivo, pero se dejó explícito que ello no reconstruye snapshots sobrescritos ni aporta IDs estables.
- El usuario pidió posponer Webflow y seguir con el núcleo técnico.

### 31 de diciembre — consolidación matemática y evaluación

- Se confirmó la prioridad de Soccer y Basketball/NBA, preservando los otros deportes para reintegración futura.
- Se recomendó una única autoridad matemática en backend, con frontend limitado a representar resultados oficiales.
- Se mantuvieron separados los modelos SOC xG/Poisson y NBA eficiencia/pace.
- Se priorizaron procedencia de labels, evaluación rolling-origin, baselines, calibración y CLV.
- Se reiteró que el stake debe permanecer en cero para modelos no validados.
- El usuario pidió incorporar esta conversación al proyecto, consolidar decisiones de chats y continuar con la auditoría matemática end-to-end.

## 5. Auditoría matemática end-to-end — hallazgos priorizados

La auditoría se basa en lectura estática del código/documentación en el HEAD consultado. No es un backtest ni una certificación de rentabilidad.

### F-01 — autoridad matemática fragmentada (P0)

- `docs/top5.js` mezcla señal propia y mercado mediante `M* = Mm + lambda * (M_modelo - Mm)`, con lambda distinto por deporte.
- El motor versionado `walters_core.py` transforma Delta mediante una logística y aplica Platt.
- El motor legacy `walters.py` utiliza una CDF normal y reglas adicionales de unidades por Delta.
- Frontend y backend Top 5 utilizan ponderaciones diferentes para el score de confianza.
- Riesgo: la misma selección puede tener probabilidades, edge, ranking y stake distintos según la ruta.
- Decisión recomendada: contrato canónico de predicción/mercado/decisión en backend; inventariar callers y retirar rutas duplicadas solo tras pruebas de paridad y compatibilidad. No hacer una reescritura total.

### F-02 — precios hipotéticos presentados junto a EV (P0)

- La ruta estática usa cuota plana 1.91 para ciertos spreads sin precio real.
- Para moneyline estimado deriva cuota desde probabilidad del feed y un margen típico supuesto.
- Un EV calculado con precio hipotético no es edge observado.
- Decisión: no mostrar edge/EV operativo ni permitir stake/ledger/calibración cuando falta cuota real, selección, línea, book y timestamp. Los escenarios hipotéticos deben etiquetarse como simulaciones.

### F-03 — ratings no completamente reproducibles as-of (P0)

- El productor persistido actual es `pipeline.py::recompute_ratings`, que consulta partidos finales de los últimos 420 días y utiliza `WaltersEngine.power_ratings`.
- El helper `walters_core.ratings_asof` corregido no es el productor operativo de `RatingRec`.
- `RatingRec` no conserva versión de algoritmo/configuración, ventana, tamaño de muestra, liga/temporada ni procedencia/versiones de resultados.
- Consumidores difieren: `Data.rating` aplica deporte, cutoff, frescura máxima y mínimo de partidos; `views.team_brief` y `api/top5.py::build_candidates` no aplican el mismo contrato.
- Decisión: diseñar contrato canónico de rating con cutoff estricto, algoritmo/configuración versionados, cobertura, ventana, shrinkage, HFA/neutralidad y provenance. Unificar productor/lector/consumidores después de pruebas sintéticas. No sustituir todavía el productor numérico.

### F-04 — «confianza» mezcla calidad de datos con probabilidad (P1)

- El score combina completitud, estabilidad, liquidez, consistencia y frescura.
- No es una probabilidad calibrada de acertar.
- Decisión: renombrar como `evidence_quality` o `data_quality_score`; mantener separados probabilidad calibrada, edge y calidad de evidencia.

### F-05 — semántica de liquidación de mercados (P1)

- Poisson/Skellam son baselines útiles, pero cada línea debe mapear correctamente victoria, push, media victoria y media pérdida.
- No generalizar la liquidación de un mercado a líneas enteras, medias y cuartos.
- La corrección de truncamiento Poisson y el test de agregación de ratings no prueban por sí solos la calibración ni la liquidación completa de todos los mercados.
- Decisión: cerrar funciones de payoff por mercado y tests exhaustivos antes de ampliar mercados.

### F-06 — SOC: evidencia de labels y cobertura (bloqueante para OOS)

- `soccer_shadow_evaluation.py` usa un split cronológico simple, no rolling-origin completo.
- El outcome se deriva del estado actual de `Match`; no enlaza todavía evidencia/settlement versionados que permitan reproducir el label original-as-known.
- El evaluador de filas shadow no reconstruye por sí solo el denominador de fixtures elegibles sin predicción.
- Faltan comparadores congelados y política completa para regulación/prórroga/penaltis/abandono/awarded.
- Decisión: definir ResultObservation/SettlementEvent append-only, revisión aprobada y vistas original-as-known/latest-approved; añadir universo de cobertura, baselines, folds y holdout bloqueado.

### F-07 — NBA: identidad, venue y labels (bloqueante para mercados derivados)

- `nba_walkforward.py` evalúa puntos por equipo mediante MAE/RMSE.
- El orden determinista de IDs no identifica localía.
- Falta crosswalk aprobado de `provider_game_id` hacia fixture canónico.
- Labels de box score y resultado final requieren políticas de evidencia diferenciadas.
- Decisión: no evaluar ganador/spread/total ni aplicar home-court hasta tener crosswalk y venue validados as-of. Mantener por ahora la tarea limitada a puntos.

### F-08 — impacto de jugadores no respaldado para SOC/NBA

- Los mapas de valoración SOC/NBA están vacíos y faltan identidades/roles/minutos/reemplazos históricos suficientes.
- Decisión: no permitir que bajas alteren probabilidades operativas hasta disponer de IDs estables, disponibilidad temporal, minutos esperados y replacement-level evidence. Mantener el trabajo offline separado.

### F-09 — evaluación predictiva, calibración y ventaja económica no son equivalentes

- Brier/Log Loss/MAE/RMSE miden aspectos predictivos.
- Reliability, slope/intercept y calibración miden calidad probabilística.
- CLV y EV requieren precios comparables con timestamps y reglas.
- Rentabilidad simulada requiere labels, precios, liquidación, costes y supuestos reproducibles.
- Decisión: reportar cada dimensión por separado; ningún umbral de 300 observaciones garantiza potencia o representatividad.

## 6. Secuencia recomendada de corrección (sin ejecutar todavía cambios de runtime)

1. Congelar inventario de rutas/callers matemáticos y crear tabla de paridad: frontend, legacy, versioned, Top 5, ledger y API.
2. Definir contrato canónico de rating as-of y mapear productor/lectores/consumidores existentes.
3. Definir contrato de precio real, mercado, selección, línea, timestamp, vig/no-vig y payoff.
4. Definir contrato de salida backend: probabilidad raw/calibrada, método/versionado, evidence quality, precio, market probability, edge, incertidumbre, abstention reason y stake eligibility.
5. Crear pruebas sintéticas de paridad y casos de frontera antes de tocar implementación.
6. Diseñar el plan por subsistemas: autoridad matemática/rating; payoff y mercados; labels/evaluación SOC; identidad/venue/evaluación NBA.
7. Ejecutar cambios solo tras aprobación de diseño y plan, con TDD y CI sobre el SHA exacto.

## 7. Criterios de aceptación de la auditoría

- Cada ruta matemática tiene una descripción exacta de inputs, fórmulas, parámetros, salidas y callers.
- Ningún precio estimado puede alimentar edge operativo, stake o resultados de ledger.
- Rating y features son reproducibles as-of y versionados.
- Probabilidad, calidad de evidencia, edge e incertidumbre son campos distintos.
- Los payoff tests cubren win/push/loss/half-win/half-loss según el mercado.
- SOC y NBA tienen labels, baselines, folds, cobertura y calibración independientes.
- La evaluación NBA no usa localía inferida por orden.
- Los resultados de CI se vinculan al SHA exacto.
- No se afirma ventaja OOS o rentabilidad sin ejecución autorizada y evidencia real.

## 8. Estado GitHub verificado en esta revisión

- Repositorio: `RonnyGambler/walters-edge`; público.
- Rama predeterminada: `main`.
- Permisos de integración observados: admin/maintain/push.
- PR #6: abierto, draft, no fusionado, mergeable=false; base `main`.
- HEAD reportado por PR #6: `c558ad58f48bf633631deead5b07a0527a631078`.
- 221 archivos cambiados en PR.
- La respuesta de workflows consultada anteriormente para el SHA `c558ad58...` no devolvió ejecuciones push; el PR body menciona workflows exitosos en SHAs anteriores. Por ello, no declarar CI verde para este HEAD hasta una consulta fresca y verificable.
- No se ejecutó ningún workflow, test, migración, backfill, proveedor ni deployment en esta auditoría.

## 9. Herramientas y complementos observados

Integraciones disponibles en el entorno de trabajo: GitHub, Firecrawl, Supabase, PostHog, Cloudflare, Linear, Browser, Webflow y Higgsfield. Context7 también está instalado para documentación de librerías. Las skills Superpowers disponibles cubren brainstorming, planificación, TDD, debugging, code review, worktrees y verificación. La lista completa de plugins puede variar según disponibilidad de cuenta.

Recomendación de uso:
- GitHub: fuente de verdad para ramas, diffs, issues, commits y CI.
- Firecrawl: investigación externa de proveedores, documentación y papers; no ejecutar tareas de pago/backfill sin autorización.
- Context7: APIs y librerías con documentación vigente.
- Supabase: solo si el proyecto usa Supabase; la arquitectura auditada actualmente contiene PostgreSQL/SQLAlchemy y no justifica migrar por el mero hecho de disponer del conector.
- PostHog: observabilidad de producto, eventos, errores y feature flags; mantener feature flags separados de activación estadística.
- Cloudflare: seguridad de borde, proxy, WAF y rate limiting; útil para resolver el gate de IP/proxy antes de producción.
- Linear: opcional para convertir hallazgos aprobados en tareas con dependencias; no es necesario si GitHub Issues/Projects ya cubre ese flujo.
- Browser: inspección manual de páginas y UI; no sustituye tests automatizados.
- Webflow/Higgsfield: no prioritarios para la fase actual de núcleo técnico.

No se encontró un plugin deportivo dedicado en la búsqueda de complementos. La adquisición de feeds SOC/NBA debe seguir evaluándose como integración de proveedor/API con licencia, cobertura, timestamps y presupuesto explícitos.

## 10. Estado final

Este documento es un registro documental. No modifica el motor, los modelos, ORM, esquema, migraciones, scheduler, endpoints, stakes, UI ni `main`. La auditoría matemática queda documentada como diagnóstico estático; los cambios de comportamiento requieren diseño aprobado, plan, pruebas y autorización específica.
