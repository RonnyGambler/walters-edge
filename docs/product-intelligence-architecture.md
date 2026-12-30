# WolfEdge — arquitectura de inteligencia cuantitativa y contextual

**Fecha:** 30 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** especificación de producto/arquitectura; no activa motores, no modifica parámetros productivos y no requiere llamadas a proveedores.

## 1. Principio del producto

WolfEdge debe evolucionar desde una página que presenta selecciones hacia un sistema de análisis deportivo que construye, contrasta, explica y evalúa sus propias estimaciones.

La inteligencia del producto combina tres capacidades:

1. **Cuantitativa:** estima distribuciones y probabilidades a partir de datos históricos y actuales verificados.
2. **Contextual/cualitativa:** interpreta información no reducida inicialmente a una estadística (alineaciones, lesiones, rotaciones, descanso, calendario y noticias) solo cuando existe fuente, identidad, vigencia y fiabilidad suficientes.
3. **Autónoma y acotada:** decide qué datos necesita, detecta conflictos, calcula escenarios, compara con mercado, cuantifica incertidumbre y se abstiene si no puede sostener una conclusión.

No se trata de un modelo de lenguaje que improvise picks. El núcleo de decisión debe ser reproducible, versionado y auditable. El lenguaje natural puede ayudar a explicar los hallazgos, pero no sustituye las comprobaciones ni crea evidencia.

## 2. Bucle de análisis por encuentro

Cada partido elegible debe recorrer un flujo común, con adaptadores y modelos distintos por deporte:

1. **Identidad:** confirmar deporte, competición, equipos, fixture y hora de inicio mediante identificadores exactos.
2. **Adquisición:** consultar únicamente fuentes permitidas y presupuestos autorizados; registrar fuente, consulta, timestamp, cobertura y errores.
3. **Validación:** detectar datos ausentes, stale, contradictorios, duplicados, fuera de rango o posteriores al cutoff.
4. **Contexto:** construir un snapshot prepartido de forma, fuerza, disponibilidad, descanso, viajes y situación competitiva. Cada factor tiene evidencia y nivel de confianza; lo desconocido permanece desconocido.
5. **Modelado:** producir distribuciones/probabilidades por mercado con un motor específico del deporte y una versión inmutable.
6. **Contraste:** comparar la estimación con cuotas reales, frescas y comparables; quitar margen cuando la información permite hacerlo. Una cuota estimada no se presenta como mercado observado.
7. **Incertidumbre:** cuantificar sensibilidad, dispersión entre escenarios, calidad/cobertura de datos y riesgo de cambio por información pendiente.
8. **Decisión:** publicar análisis, esperar nueva información o abstenerse. No forzar un Top 5 cuando no hay candidatos fiables.
9. **Explicación:** mostrar factores principales, factores ausentes, contradicciones, timestamp y versión del modelo.
10. **Evaluación:** una vez conocido el resultado, registrar outcome y comparar predicción con realidad mediante evaluación temporal OOS. El resultado no reescribe la predicción original.

## 3. Separación de responsabilidades

### Plataforma común
- Identidad canónica de partidos/equipos y crosswalks exactos por proveedor.
- Registro temporal de extracciones, observaciones, cuotas y resultados.
- Provenance, freshness, cobertura, calidad y detección de conflictos.
- Calendario, scheduler, límites de presupuesto y auditoría.
- Motor de decisión/abstención y contratos de salida comunes.

### Motor SOC
- xG/xGA y fuerza ofensiva/defensiva as-of.
- Poisson y, si la evidencia lo justifica, Dixon-Coles u otra distribución validada.
- Ajustes de localía, competición y ritmo/estado del partido cuando sean identificables.
- Probabilidades 1X2, goles y mercados compatibles con la evidencia.
- Contexto de jugadores solo después de resolver identidad, disponibilidad temporal y valor predictivo OOS.

### Motor NBA
- Ratings ofensivos/defensivos, pace, eficiencia y localía.
- Descanso, back-to-back, viajes, rotaciones y disponibilidad solo con fuentes fiables.
- Distribución de margen y total, con incertidumbre de parámetros y alineación.
- No reutilizar distribuciones ni coeficientes de fútbol.

Los deportes secundarios quedan fuera del foco de primera entrega hasta que SOC y NBA tengan una base sólida.

## 4. Cualitativo convertido en evidencia

El contexto no debe convertirse en una puntuación arbitraria. Cada señal cualitativa se registra con:

- entidad exacta (jugador, equipo, partido);
- fuente y referencia de origen;
- `observed_at` y, si existe, `published_at`/vigencia;
- estado normalizado y texto original cuando la licencia lo permita;
- confianza de identidad y cobertura;
- si estaba disponible antes del cutoff de predicción;
- efecto estimado y método que respalda ese efecto.

Ejemplo: «jugador importante ausente» no puede reducir automáticamente la probabilidad de victoria. Primero hay que verificar jugador/equipo/partido, estado, momento de publicación y relevancia cuantificada mediante datos históricos. Si el impacto no se ha validado, se muestra como contexto pendiente, no como ajuste numérico.

Noticias y motivación son especialmente vulnerables a sesgo narrativo. No se convierten en features predictivas hasta definir etiquetas reproducibles y demostrar contribución incremental OOS.

## 5. Motor de decisión y abstención

El sistema debe elegir una de estas salidas:

- **Análisis disponible:** identidad y datos mínimos verificados; presenta probabilidades e incertidumbre.
- **Análisis provisional:** faltan datos que pueden cambiar el escenario; indica qué falta y cuándo reevaluar.
- **Sin señal de mercado:** hay estimación, pero no existe ventaja demostrable frente a una cuota real y fresca.
- **Abstención:** conflicto de identidad, datos insuficientes/stale, modelo fuera de dominio o incertidumbre excesiva.
- **No evaluable:** no hay outcome, mercado comparable o cobertura suficiente para medir.

La ausencia de una recomendación es un resultado correcto. No se rellena el Top 5 por cuota, popularidad ni obligación de mostrar cinco partidos.

## 6. Aprendizaje y mejora controlados

WolfEdge puede aprender de sus errores, pero no debe autoeditar parámetros productivos en tiempo real.

Bucle de mejora:
1. conservar predicción original, features/cutoff, odds y versión;
2. esperar resultado y cerrar la evaluación sin reescribir el pasado;
3. medir Brier, Log Loss y calibración para probabilidades; MAE/RMSE para estimaciones de puntos/goles;
4. segmentar por deporte, liga, mercado, horizonte, versión y régimen de datos;
5. proponer cambios en train;
6. validar con walk-forward y holdout OOS intacto;
7. comparar con baseline y mercado, reportar intervalos e incertidumbre;
8. promover solo mediante aprobación y release versionado, con rollback.

La muestra mínima de 300 observaciones OOS por calibración sigue siendo un gate, no una garantía de calidad. También deben revisarse estabilidad, cobertura, sesgo por liga y drift.

## 7. Experiencia premium

La pantalla de partido debe responder en orden:

1. ¿Qué partido es y cuándo empieza?
2. ¿Qué datos se han podido verificar y hasta qué hora?
3. ¿Qué estima WolfEdge y con qué incertidumbre?
4. ¿Qué factores explican la estimación y cuáles faltan?
5. ¿Cómo se compara con el mercado observado?
6. ¿Por qué existe o no existe una señal?
7. ¿Cómo se comportó esta versión en evaluación histórica comparable?

La página principal debe priorizar SOC y NBA, con navegación clara y sin mezclar modelos experimentales con resultados validados. El usuario debe distinguir de un vistazo entre observación, estimación, simulación y evidencia OOS.

## 8. Gates no negociables

- Ninguna señal sin identidad y temporalidad verificables.
- Ningún dato posterior al cutoff en una predicción prepartido.
- Ningún ajuste contextual sin evidencia trazable.
- Ninguna cuota sintética presentada como cuota de mercado.
- Ninguna rentabilidad/edge proclamada sin evaluación OOS reproducible.
- Ningún modelo experimental conectado a stakes live antes de superar gates.
- Ninguna autoactualización de parámetros productivos sin validación, versionado, aprobación y rollback.
- Ningún backfill ni gasto de proveedor sin presupuesto/autorización explícitos.

## 9. Orden de construcción

1. Cerrar CI y el contrato append-only de lesiones sin crear aún tablas ni integrarlo al pipeline live.
2. Congelar hardening salvo defectos o gates de seguridad reales.
3. Definir el contrato común de análisis/abstención y provenance.
4. Reconciliar la lógica predictiva frontend con los motores backend; evitar dos fuentes de verdad.
5. Entregar experiencia SOC de partido y estado de evidencia.
6. Completar evaluación walk-forward/OOS SOC.
7. Construir experiencia y motor NBA independientes cuando fuente/crosswalk estén validados.
8. Consolidar sistema visual y recorridos móviles.
9. Promover capacidades solo tras gates medibles y aprobación.

**Definición de éxito:** WolfEdge no es «autónomo» porque genere una selección automáticamente. Lo es cuando puede investigar con límites, razonar con datos verificables, explicar sus conclusiones, reconocer lo que no sabe y mejorar mediante evaluación sin falsear evidencia.
