# WolfEdge — auditoría matemática y de coherencia de la fórmula

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Alcance activo:** Soccer y Basketball (NBA). Otros deportes permanecen en el alcance futuro, pero no son objetivo de esta auditoría de implementación.  
**Tipo:** revisión estática de código y contratos; no es backtest ni evaluación de rendimiento.

## Dictamen ejecutivo

La fórmula tiene una base razonable: power ratings, margen contra mercado, distribuciones por deporte, ajustes contextuales, probabilidades sin vig, calibración Platt y límites de exposición. Sin embargo, **todavía no es una fórmula única y coherente de extremo a extremo**. La página estática, el motor versionado, el motor legacy y los selectores Top 5 difieren en su matemática y/o sus umbrales.

**Valoración de preparación actual: 4/10.** No significa que la fórmula tenga una tasa de acierto de 40 %, ni es una estimación de rentabilidad. Es una valoración de la madurez matemática, coherencia de implementación, trazabilidad y evidencia disponible. La arquitectura tiene fundamentos útiles; la evidencia de calibración y ventaja OOS sigue siendo insuficiente/no demostrada.

## 1. Mapa de las implementaciones encontradas

### Página estática — `docs/top5.js` (T5 2.1)

- Mezcla el margen del modelo con un margen justo derivado del mercado: `M* = Mm + lambda * (M_modelo - Mm)`.
- Usa `lambda=0.20` para NBA y `0.15` para Soccer; por tanto, el resultado queda muy anclado al mercado.
- NBA usa una distribución normal discretizada; Soccer usa Skellam a partir de medias Poisson y un total esperado.
- Para hándicaps no estimados, el código usa cuota plana 1.91; no es el precio real del mercado. Para moneyline estimado construye una cuota a partir de una probabilidad del feed y un margen típico supuesto.
- Calcula EV y tamaño con una aproximación de Kelly fraccional, con techo de una unidad.
- La confianza se calcula con completitud, liquidez, consistencia, frescura y sanity. Es un índice de calidad de datos, no una probabilidad de acertar.
- El texto de metodología declara explícitamente “modo prueba” y “modelo sin calibrar”.

### Motor versionado — `backend/app/engine/walters_core.py`

- Forma un margen a partir de ratings y ajustes contextuales.
- Calcula `p_raw = sigmoid(1.702 * |Delta| / sd)`, aplica Platt y compara `p_cal` con la probabilidad de mercado sin margen.
- Utiliza calibración por deporte mediante `load_params_for_sport` en el pipeline versionado.
- Impone gates de datos, calibración, edge y outliers antes de persistir stakes.
- Sus ratings semanales usan un blend recursivo; se detectó y corrigió que varios partidos del mismo equipo en una semana podían sobrescribirse en vez de agregarse.

### Motor anterior — `backend/app/engine/walters.py` y `backend/app/pipeline.py`

- Convierte Delta con la CDF normal `Φ(Delta/sd)`, no con la transformación logística del motor versionado.
- Tiene reglas de unidades por Delta adicionales a las reglas por edge.
- La ruta legacy carga parámetros de calibración compartidos; no debe confundirse con el pipeline versionado por deporte.
- Debe quedar aislada/deprecada cuando la ruta versionada esté plenamente verificada.

### Selectores Top 5

- El selector frontend y el backend no usan la misma ponderación de confianza ni exactamente los mismos filtros.
- Frontend: pesos 35/25/15/15/10 para completitud/liquidez/consistencia/frescura/sanity.
- Backend: pesos 30/25/20/15/10 para completitud/estabilidad/liquidez/consistencia/frescura.
- La misma etiqueta “confianza” puede representar scores distintos según la ruta. No debe presentarse como probabilidad predictiva.

## 2. Fortalezas matemáticas

1. **Comparación con mercado:** retirar el vig antes de calcular edge es una decisión correcta como baseline de comparación.
2. **Separación por deporte:** disponer de escalas y calibraciones independientes evita asumir que un punto de NBA equivale a un gol de Soccer.
3. **Distribuciones con semántica deportiva:** Poisson/Skellam son puntos de partida naturales para conteos y diferencias de goles; la normal discretizada puede servir de aproximación para márgenes NBA.
4. **Contexto explicable:** localía, descanso, lesiones y clima aparecen como ajustes identificables, no como una caja negra.
5. **Abstención:** el motor puede devolver cero unidades si faltan datos, calibración o hay edge sospechoso.
6. **Calibración separada del ajuste:** Platt permite corregir la escala de probabilidades sin cambiar automáticamente el rating subyacente.
7. **Versionado y trazabilidad:** el pipeline versionado y los gates de calibración son una base correcta para auditoría.

## 3. Hallazgos prioritarios

### F-01 — Fórmula duplicada entre página, backend y legacy (P0)

La página estática mezcla 15–20 % de señal propia con 80–85 % de mercado y usa EV con cuotas supuestas. El pipeline versionado calcula una probabilidad logística de Delta, calibra y compara contra mercado sin vig. El motor legacy usa CDF normal. Además, frontend/backend Top 5 puntúan la confianza de forma diferente.

**Impacto:** dos rutas pueden mostrar probabilidades, edges, confianza o rankings distintos para el mismo evento. La afirmación “un solo motor” no queda garantizada para todas las modalidades de ejecución.

**Acción:** fijar `walters_core` como única autoridad de predicción versionada; definir un contrato de salida compartido; hacer que la UI solo presente el payload aprobado del backend. Mantener el modo estático como demostración no operativa hasta esa consolidación.

### F-02 — Cuotas de hándicap estimadas en la página estática (P0)

La ruta estática usa 1.91 cuando no dispone de precio real del hándicap. Un EV basado en precio supuesto no es edge observado contra el mercado.

**Impacto:** riesgo de mostrar valor aparente que puede desaparecer con el precio real.

**Acción:** no mostrar edge/EV operativo si no hay precio real y timestamp de la cuota. Etiquetar cálculos hipotéticos como simulaciones y no permitir que alimenten registro, calibración ni stake.

### F-03 — Coeficientes manuales aún no demostrados (P1)

Los valores de localía, viaje, descanso, rebote, lesión, multiplicadores de estado, mezcla xG y blend semanal son parámetros manuales. El código los explica, pero eso no demuestra que su magnitud ni signo sean estables para cada liga/temporada.

**Impacto:** doble conteo, sesgo por liga, sobreajuste y degradación cuando cambian calendarios, plantillas o reglas.

**Acción:** conservarlos como hipótesis iniciales; estimar su contribución incremental con walk-forward y ablación por familia. No ajustar coeficientes con resultados del holdout.

### F-04 — Confianza es calidad de información, no probabilidad (P1)

Los componentes de confianza mezclan completitud, estabilidad del Delta, número de casas, consistencia histórica y frescura. Algunos son proxies binarios o heurísticos. El score no está calibrado contra frecuencia de acierto.

**Impacto:** el usuario puede interpretar “confianza alta” como una probabilidad alta aunque el score solo mida disponibilidad/consistencia de datos.

**Acción:** renombrar semánticamente como `data_quality_score` o `evidence_quality`; mantener probabilidad calibrada como campo separado. Validar cada componente por su utilidad real para la calidad del forecast.

### F-05 — Poisson independiente y semántica de totales incompleta (P1)

La expectativa de goles mezcla promedios recientes de xG a favor y en contra con un boost local fijo. No incorpora explícitamente fuerza de liga, venue splits, shrinkage por tamaño muestral, dependencia entre marcadores ni cambios de régimen. El cálculo actual de over/under tampoco expresa de forma completa push y líneas asiáticas de cuarto.

**Impacto:** probabilidades de totales potencialmente sesgadas, especialmente en líneas enteras/cuarto y muestras pequeñas.

**Acción:** mantenerlo como baseline; definir una función de liquidación probabilística con win/push/loss para cada tipo de línea; probar calibración y comparar contra baseline de mercado. No ampliar mercados hasta cerrar semántica.

### F-06 — Normalización del score Poisson truncaba masa (P1; corregido en staging)

La matriz de marcador tenía un máximo fijo de 10 goles. En `result_probs`, la probabilidad visitante se obtenía como complemento de local+empate, asignando implícitamente toda la masa truncada al visitante. Esto podía romper simetría.

**Corrección:** la matriz por defecto ahora amplía el rango hasta que la cola omitida sea inferior a 1e-12 y calcula explícitamente local/empate/visitante. Se añadieron validaciones de entrada. Prueba sintética de simetría y masa añadida.

### F-07 — Rating semanal podía descartar partidos NBA (P1; corregido en staging)

`ratings_asof` agrupaba partidos por semana ISO y asignaba una sola estimación por equipo a un diccionario. Si el equipo jugaba varios partidos esa semana, el último registro iterado sobrescribía los anteriores.

**Corrección:** acumular todas las estimaciones de partido por equipo y promediarlas antes del blend semanal. Se añadió una prueba sintética que comprueba la agregación de varios partidos de un equipo durante la misma semana.

### F-08 — Evidencia de etiquetas históricas aún no es as-of (P0 para validar OOS)

La auditoría temporal anterior encontró que los targets SOC/NBA pueden depender de resultados corregidos o de la última observación disponible hoy, sin reconstrucción completa por `known_at`.

**Impacto:** una métrica OOS puede cambiar retrospectivamente por correcciones que no eran conocidas en la fecha simulada.

**Acción:** continuar el contrato de evidencia inmutable y no usar las métricas actuales como prueba definitiva de ventaja hasta que los labels sean reproducibles as-of.

### F-09 — Validación NBA todavía no demuestra mercados (P1)

El walk-forward NBA existente evalúa error de puntos con orden determinista de equipos, pero no cuenta con venue/home-away versionado ni valida probabilidades de ganador, spread o total.

**Acción:** mantener sus resultados etiquetados como precisión de puntos; no extrapolarlos a mercados.

### F-10 — RatingRec no conserva una definición histórica/versionada suficiente (P0 para unificar ratings)

La ruta que actualmente genera los registros persistidos es `backend/app/pipeline.py::recompute_ratings`: consulta partidos finales de los últimos 420 días, construye márgenes de marcador, y llama a `WaltersEngine.power_ratings`. El cálculo usa mínimos cuadrados iterativos regularizados (ridge), recorta cada margen según el límite configurado por deporte y estima HFA con regularización hacia un prior. No utiliza el helper `walters_core.ratings_asof`.

El registro `RatingRec` solo persiste `team_id`, `sport`, `rating`, `index` y `as_of`. No conserva la versión del algoritmo/configuración, ventana de entrenamiento, número de partidos, liga/temporada, cobertura, ni procedencia/versión de los resultados usados. El rating se recalcula con el reloj actual; por tanto, el valor persistido hoy no permite reconstruir por sí solo qué rating habría estado disponible para un partido histórico concreto. La ventana de 420 días tampoco distingue explícitamente temporadas o cambios de régimen.

La ruta versionada `backend/app/engine/pipeline.py::Data.rating` añade controles de deporte, antigüedad máxima de siete días y al menos cinco partidos previos, pero consume ese mismo `RatingRec` actual. Esos controles reducen algunos usos incorrectos; no convierten el registro en una serie histórica as-of. La ruta legacy `team_state` lee el registro directamente y no aplica esos mismos controles.

**Impacto:** la fórmula puede usar una base de rating técnicamente calculada, pero no completamente reproducible por fecha, temporada y versión. Esto limita la evaluación walk-forward y dificulta explicar cambios de rating o comparar algoritmos de forma segura.

**Acción:** antes de sustituir el productor actual, definir un contrato canónico de rating con cutoff estricto, ventana/temporada explícitas, número y cobertura de partidos, tratamiento de localía neutral, shrinkage, orden determinista, versión de algoritmo/configuración y provenance de resultados. Mantener snapshots inmutables o una reconstrucción determinista por cutoff. SOC y NBA compartirán el contrato y los controles, pero conservarán escalas, features y estimadores propios. No activar el nuevo productor hasta comparar ambos en pruebas sintéticas y validar temporalmente los labels.

### F-11 — Consumidores de ratings no comparten un gate de frescura (P1)

La inspección de consumidores encontró tres comportamientos distintos: el motor versionado `Data.rating` exige rating del mismo deporte, `as_of` anterior al kickoff, antigüedad máxima de siete días y al menos cinco partidos previos; el resumen de equipo en `views.team_brief` expone el último rating sin mostrar su timestamp ni frescura; y `api/top5.py::build_candidates` comprueba principalmente que exista un `RatingRec` para ambos equipos al construir el campo de datos faltantes, sin validar allí su edad o versión. La tarea diaria `recalculate_ratings_and_top5` recalcula ratings y luego ejecuta el pipeline versionado y Top 5.

**Impacto:** el payload explicativo y la etiqueta de completitud pueden dar una impresión de rating vigente aunque esas vistas no apliquen el mismo contrato temporal del motor. La predicción versionada sí tiene un control más estricto, pero las proyecciones de equipo y el indicador de datos faltantes no están alineados.

**Acción:** un único lector/validador de rating debe devolver valor, versión, cutoff, edad y suficiencia de muestra. Las vistas deben mostrar procedencia/frescura o abstenerse de mostrarlo; Top 5 debe derivar su estado de completitud del mismo contrato, no de mera existencia de fila. No introducir gates nuevos en producción hasta acordar el contrato y cubrir sus casos con pruebas.

## 4. Evaluación por dimensión

| Dimensión | Valoración | Motivo |
|---|---:|---|
| Fundamentos matemáticos | 6/10 | Primitivas razonables, pero varias familias y supuestos manuales |
| Coherencia entre implementaciones | 3/10 | Diferencias frontend/backend/legacy |
| Calidad y semántica de inputs | 4/10 | Hay controles, pero faltan contratos/labels as-of completos |
| Calibración demostrable | 2/10 | No hay evidencia OOS vigente suficiente y verificable en esta auditoría |
| Trazabilidad y guardrails | 7/10 | Versionado, abstención, límites y contratos en progreso |
| Preparación para uso operativo | 3/10 | Precio estimado en ruta estática y divergencia de motores |

**Nota global de preparación: 4/10.** Es una valoración de madurez técnica, no de acierto o rentabilidad.

## 5. Arquitectura matemática recomendada

Para cada deporte y mercado:

1. **Datos y evidencia:** identidad canónica, cobertura, timestamps, fuente, calidad y snapshot de mercado real.
2. **Features as-of:** solo información conocida antes del kickoff; ventanas y shrinkage explícitos.
3. **Modelo base independiente por deporte:** Soccer xG/Poisson o alternativa validada; NBA eficiencia/pace y margen; sin transferir coeficientes entre deportes.
4. **Distribución predictiva:** modelar incertidumbre y distribución del resultado, no solo un Delta puntual.
5. **Calibración:** por deporte/mercado/versión, entrenada solo con predicciones versionadas y labels as-of aprobados.
6. **Mercado:** quitar vig con método documentado; manejar pushes y líneas asiáticas.
7. **Edge:** diferencia entre probabilidad calibrada y probabilidad de mercado comparable, con incertidumbre.
8. **Decisión/abstención:** requisitos de calidad, precio fresco, cobertura, edge robusto y límites.
9. **Auditoría:** guardar modelo, features, cutoff, cuotas, calibración, razones de abstención y resultado/evidencia.

No combinar automáticamente un ajuste contextual con el modelo si no demuestra mejora incremental fuera de muestra.

## 6. Plan de trabajo derivado

### P0 — Coherencia de la fórmula
- Inventariar todos los puntos de entrada y confirmar cuál motor se ejecuta en cada modo.
- Congelar la salida canónica versionada y eliminar la doble interpretación de “confianza”.
- Impedir edge operativo cuando el precio sea estimado.
- Añadir pruebas de paridad de payload para frontend y backend.

### P0 — Contrato de ratings (nuevo gate)
- Trazar todos los productores y consumidores de `RatingRec` y confirmar el flujo ejecutado por cada tarea.\n- Unificar el gate de frescura/suficiencia entre motor, vistas y Top 5.
- Especificar snapshots/versiones de rating reproducibles por cutoff; no reutilizar un rating recalculado hoy como si fuera histórico.
- Mantener SOC/NBA aislados por deporte, con contratos compartidos de provenance y temporalidad.
- Comparar el productor legacy y el candidato con fixtures sintéticos deterministas; no cambiar el productor operativo hasta superar los gates.

### P1 — Modelos y validación
- Completar correcciones sintéticas de ratings y distribución Poisson.
- Definir liquidación probabilística de totales y líneas de cuarto.
- Auditar la procedencia de cada coeficiente.
- Ablación por familias de variables en walk-forward.
- SOC: 1X2/score distributions con Brier y Log Loss, cuando los labels sean as-of.
- NBA: primero MAE/RMSE de puntos; después margen/mercado solo cuando venue y labels estén validados.

### Paralelo — Observabilidad y producto
- Diferenciar claramente data quality, calibrated probability y market edge.
- Registrar el motivo de cada abstención.
- Mantener la UI fuera del cálculo y consumir únicamente proyecciones públicas aprobadas.
- Mantener fuera de alcance UI visual y publicación mientras se cierra el núcleo.

## 7. Límites de esta auditoría

No se ejecutó backtest con datos reales, no se descargaron históricos, no se llamaron endpoints deportivos, no se consumieron créditos de proveedores y no se activó ninguna calibración. No se afirma ventaja, rentabilidad, tasa de acierto ni superioridad frente al mercado.


## Validación de las correcciones sintéticas (31 Dec 2026)

- Workflow #1179, run `52994603738`, passed on code/test SHA `cf76991b2e807d63a856986fdc4fef1e7773d0f1`.
- Resultado: **834 passed, 1 warning, 7 subtests passed**; PostgreSQL initialization, migrations, ledger validation and backend/ledger suite completed successfully.
- El test de agregación semanal confirma el helper `ratings_asof`; no demuestra que este helper genere los `RatingRec` operativos, porque el pipeline actual recalcula esos registros mediante `WaltersEngine.power_ratings`.
- El test Poisson confirma simetría y masa para el rango adaptativo por defecto; no valida todavía la liquidación de líneas enteras/cuarto ni la calibración predictiva real.
- La CI valida el SHA de código/tests anterior, no los commits documentales posteriores.

## Revisión adicional del productor de ratings (31 Dec 2026)

La inspección directa de `recompute_ratings`, `WaltersEngine.power_ratings`, `RatingRec` y `Data.rating` confirma F-10. El helper `ratings_asof` corregido no es el productor operativo; el productor actual es el solver iterativo legacy. El nuevo contrato debe resolver primero la reproducibilidad histórica y la versionación, no limitarse a sustituir el algoritmo numérico. No se modificó código de predicción, modelo ORM, esquema, migraciones ni tareas; este commit solo amplía la auditoría.

## Consumidores y cadencia de ratings (31 Dec 2026)

La tarea `recalculate_ratings_and_top5` ejecuta `ingest_results`, liquidación, `recompute_ratings`, pipeline versionado `run_all` y generación de Top 5. Se verificaron consumidores en `views.team_brief` y `api/top5.py::build_candidates`; sus controles de frescura/explicación no son equivalentes a `engine.pipeline.Data.rating`. Esto amplía F-10 con F-11. Solo se modificó esta auditoría documental; no se cambió la ejecución de tareas ni el comportamiento de la página.
