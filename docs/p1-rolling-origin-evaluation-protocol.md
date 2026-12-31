# WolfEdge — protocolo propuesto de evaluación temporal rolling-origin

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** propuesta metodológica para revisión; no ejecutada ni aprobada para activar modelos.

## 1. Propósito y límites

Definir un protocolo reproducible para estimar el comportamiento fuera de muestra (OOS) sin reutilizar información futura ni seleccionar retrospectivamente el protocolo que mejor resultado produzca.

Este documento no afirma que exista edge, rentabilidad ni capacidad predictiva. No genera predicciones, no consulta bases de datos ni proveedores, no descarga históricos y no cambia el runtime. Los umbrales numéricos aquí indicados son gates propuestos y requieren aprobación antes de aplicarse.

## 2. Unidad de evaluación y aislamiento

- Congelar cada experimento por deporte, mercado, competición/edición, ventana temporal, versión de motor, versión de features, normalizador y versión del evaluador.
- No mezclar SOC con NBA ni transferir parámetros entre deportes.
- No mezclar mercados: SOC 1X2, totals, handicap y mercados de jugador se evalúan por separado. NBA puntos de equipo, margen, ganador, spread y total también son tareas distintas.
- Registrar explícitamente el universo elegible, exclusiones, abstenciones y cobertura. No presentar solo los fixtures que el modelo pudo resolver.
- Mantener el alcance multideporte de WolfEdge: SOC y NBA son prioridades temporales; los demás deportes siguen en el roadmap y requerirán contratos y protocolos propios antes de evaluación.

## 3. Congelación temporal y prevención de leakage

Para cada fixture objetivo:

1. Definir cutoff de features estrictamente anterior al kickoff/tipoff.
2. Incluir solo observaciones con `observed_at < cutoff` y fecha/validez compatible con el contexto.
3. Elegir la última versión conocida por namespace completo antes de filtrar estado o fecha; no permitir que una corrección posterior resucite una versión antigua.
4. Resolver identidades, competición/edición y fixture con crosswalk aprobado; ante ambigüedad, excluir y contabilizar como abstención.
5. Guardar hash/snapshot mínimo de inputs, fuente, normalizador, motor, cutoff y reglas de elegibilidad.
6. Obtener el label desde la política aprobada de ResultObservation/SettlementEvent. No usar silenciosamente el marcador actual de Match como verdad histórica.
7. Las correcciones tardías se reportan en dos vistas separadas: original-as-known y latest-approved. No reescribir resultados de experimentos publicados.

No se permite usar noticias, alineaciones, lesiones, estadísticas, cuotas ni correcciones publicadas después del cutoff como features. Si la fuente solo ofrece timestamp de captura y no publicación, documentar esa limitación y no atribuirle conocimiento anterior.

## 4. Diseño rolling-origin

Propuesta inicial: expanding window con orígenes cronológicos sucesivos.

- Establecer una ventana inicial de entrenamiento que cubra al menos una temporada/periodo representativo del deporte y competición. La longitud exacta se fija antes del holdout y según cobertura.
- Para cada fold, entrenar/ajustar solo con datos anteriores al origen; evaluar en el siguiente bloque temporal contiguo.
- Avanzar el origen y repetir. Los bloques de test no se solapan en el reporte primario.
- Aplicar embargo temporal entre train y test cuando exista riesgo de etiquetas tardías, ventanas de features solapadas o publicaciones/correcciones diferidas. La duración se determina con la latencia observada y se documenta antes de ejecutar.
- Mantener una última ventana final bloqueada como confirmación. No usarla para elegir features, hiperparámetros, umbrales ni calibración.
- Registrar cada fold, rango, conteos, cobertura, exclusiones y versión. Si una fold no tiene datos suficientes, reportarla como no evaluable, no rellenarla.
- Cualquier cambio de modelo o protocolo después de inspeccionar resultados requiere una nueva versión y un nuevo holdout no consultado.

La calibración se ajusta dentro de cada fold exclusivamente con train (o una subdivisión temporal interna); nunca con el test de ese fold. Las transformaciones, imputaciones y selección de features también se ajustan dentro de train.

## 5. Métricas por tarea

### SOC — 1X2

- Primarias: multiclass Brier y Log Loss.
- Secundarias: calibración por bins con tamaños e intervalos, accuracy solo descriptiva, cobertura/abstención y breakdown por competición/temporada.
- Comparadores: baseline de frecuencias históricas calculado solo con train; baseline de mercado solo si existe snapshot pre-kickoff licenciado, con timestamp y reglas de cierre explícitas.
- No interpretar Brier/Log Loss aislados como rentabilidad o edge.

### NBA — etapa actual

- Primarias: MAE y RMSE de puntos por equipo, reportadas por fold y en agregado.
- Reportar también sesgo medio (error firmado), cobertura y distribución de errores por equipo/temporada.
- El esquema actual carece de venue/home-away. Por tanto, no publicar evaluación de ganador, spread o total a partir de la ruta actual. El orden determinista de equipos no equivale a localía.
- No activar ni usar el parámetro de home-court hasta que venue esté validado y disponible as-of para cada fixture.

### Otras tareas/deportes

Cada deporte/mercado necesita labels, métricas y baselines específicos. No se deben copiar umbrales SOC 1X2 a NBA u otros deportes sin justificación y aprobación.

## 6. Comparación y valor incremental

- Comparar cada versión contra un baseline simple predefinido y reproducible.
- La comparación de mercado requiere cuotas con fuente, mercado, selección, reglas, timestamp, margen/vig y licencia/retención. No reconstruir cuotas de cierre a partir de datos actuales.
- Reportar diferencias emparejadas por fixture y fold; incluir intervalos de incertidumbre y dispersión temporal.
- Propuesta: bootstrap por bloques temporales (p. ej., semana/jornada) para preservar dependencia entre fixtures cercanos; documentar sensibilidad a la longitud del bloque.
- Mostrar resultados agregados y por competición/temporada. Un agregado favorable no compensa un colapso material en subgrupos sin explicación.
- Separar rendimiento predictivo, calibración, valor frente a mercado y rentabilidad simulada. Cada una exige supuestos y evidencia propios.

## 7. Tamaño de muestra y cobertura

- El mínimo de 300 observaciones OOS existente para candidatos de calibración es un gate técnico, no una garantía de potencia, representatividad ni estabilidad.
- Reportar n elegible, n evaluado, n abstención, n excluido y motivos; cobertura por competición, temporada y equipo.
- No combinar folds para ocultar cambios de distribución o ausencia de cobertura.
- Definir mínimos por subgrupo y análisis de incertidumbre antes de abrir el holdout. Si el intervalo es demasiado amplio, declarar inconcluso.
- No extrapolar a competiciones, temporadas o deportes no representados.

## 8. Contexto cualitativo y jugadores

Lesiones, alineaciones, minutos, descanso, viajes y noticias solo se incorporan como features si se conserva identidad estable, fuente, published_at/captured_at, validez y cutoff. Medir su valor incremental frente al modelo cuantitativo base mediante ablaciones predefinidas y folds idénticos. No atribuir causalidad por correlación ni activar un factor contextual por intuición.

## 9. Reporte mínimo reproducible

Cada ejecución debe emitir:
- experiment_id, protocolo_version, evaluator_version, engine_version, feature/normalizer versions;
- deporte, mercado, competición/edición y rangos temporales de cada fold;
- cutoff policy, embargo y label policy;
- source/provider namespaces y coverage;
- n elegible/evaluado/abstención/excluido con razones;
- métricas por fold, agregado, baseline y diferencias emparejadas;
- intervalos de incertidumbre y subgrupos;
- hashes de inputs/configuración y timestamp de ejecución;
- estado `descriptive_only`, `inconclusive` o `eligible_for_manual_review`.

Ningún reporte de evaluación activa automáticamente calibración o predicción live.

## 10. Gates antes de ejecución OOS definitiva

- [ ] Aprobar política de evidencia/labels y vistas original-as-known/latest-approved.
- [ ] Aprobar fuentes, namespace, licencias y retención.
- [ ] Congelar folds, ventana, embargo, baselines, métricas y subgrupos antes de abrir holdout.
- [ ] Aprobar criterios de cobertura y tamaño de muestra por deporte/mercado.
- [ ] Verificar temporalidad y reproducibilidad con datos sintéticos.
- [ ] Revisar código de evaluación y testear leakage deliberado.
- [ ] Autorizar por separado cualquier carga histórica, consumo de proveedor o ejecución sobre datos reales.
- [ ] Revisar resultados OOS y estabilidad; la activación requiere aprobación manual separada.

## 11. Estado de implementación

Solo propuesta documental. No se cambió ningún evaluador, modelo, calibrador, ORM, schema, migración, scheduler, endpoint, UI o stake. No se consultó DB ni proveedor, no hubo backfill, gasto ni deployment.
