# WolfEdge — metodología de valoración individual e impacto de ausencias

**Estado:** diseño técnico; no hay pesos productivos ni impactos individuales activados.  
**Revisión:** 30 de diciembre de 2026.  
**Ámbito:** SOC primero; NBA en paralelo solo para evaluación de fuentes. No incluye NFL/MLB.

## 1. Decisión de seguridad del modelo

No rellenar `player_values.json` con puntuaciones manuales, valor de mercado, fama o intuición. El archivo permanece vacío hasta que existan observaciones históricas verificables y una evaluación temporal independiente.

Una lesión no equivale automáticamente a una baja, y una baja no equivale a perder el valor completo del jugador. El impacto depende de:
- probabilidad de que no juegue o de que tenga minutos restringidos;
- minutos/posesiones esperados si estuviera disponible;
- contribución estimada por encima del reemplazo de su misma función;
- calidad del sustituto y cambios de rol/rotación;
- incertidumbre de la fuente y del propio estimador.

Los estados `unknown`, `probable`, `questionable`, `doubtful` y `out` deben conservarse separados. No convertir automáticamente `unknown` en `out`, ni `probable` en titular confirmado. Una fuente que no informa lesiones no acredita que el equipo esté sano.

## 2. Contrato de datos común

Cada observación de jugador debe conservar, como mínimo:
- deporte, competición, temporada, equipo y jugador;
- ID canónico del jugador en el proveedor y crosswalk interno validado;
- fixture/game ID, rol/posición y minutos/posesiones;
- estadísticas brutas y métricas derivadas, con versión del normalizador;
- proveedor, URL/documento de procedencia cuando proceda, `observed_at`, `updated_at` y `available_at`;
- estado de cobertura del proveedor para esa competición/temporada;
- estado de validación y motivo de exclusión.

Las features de una predicción solo pueden usar registros con disponibilidad estrictamente anterior al corte de predicción y al kickoff. Una corrección posterior al partido no se puede reintroducir retrospectivamente como si hubiera estado disponible antes del encuentro.

El emparejamiento de jugadores entre fuentes exige ID estable o crosswalk revisado y versionado. No unir por nombre solamente. Traspasos, homónimos, transliteraciones y cambios de equipo deben producir una relación explícita o abstención.

## 3. SOC — fútbol

### Fuentes y límites conocidos

1. **API-Football** ya está conectado para fixtures, estadísticas e injuries. El endpoint de lesiones puede aportar jugadores ausentes, pero la cobertura se debe comprobar por liga/temporada antes de cada uso. El plan gratuito publicado tiene límite de peticiones y cobertura histórica restringida; mantener el presupuesto interno actual de 85 solicitudes/día y no añadir polling de jugadores sin análisis de coste. La integración de lineups confirmadas todavía no existe.
2. **StatsBomb Open Data** ofrece eventos y alineaciones en JSON para competiciones/temporadas seleccionadas. Es útil para investigación y prototipos, no para asumir cobertura completa de las ligas prioritarias. Sus condiciones exigen atribución a StatsBomb y uso de su logo al publicar análisis basados en esos datos.
3. El paper *A Skellam Regression Model for Quantifying Positional Value in Soccer* (Pelechrinis y Winston, 2018; versión consultada en arXiv) propone estimar contribución por línea/posición y nivel del jugador y convertirla a expected league points added above replacement (eLPAR). Es una referencia metodológica, no un modelo listo para desplegar: utiliza ratings FIFA como prior, y el propio trabajo reconoce problemas de colinealidad y datos de tracking propietarios. WolfEdge no dispone de esos ratings ni tracking; no copiar sus coeficientes.

### Propuesta de estimación

- Construir una unidad de análisis por jugador-partido con minutos reales y métricas de contribución disponibles y verificadas.
- Separar al menos portero, defensa, mediocampo y ataque; subdividir roles solo cuando la muestra sea suficiente.
- Empezar con métricas observables y normalizadas por 90 minutos: goles y asistencias con cautela, xG/xA cuando la fuente los entregue con cobertura verificada, tiros, creación, progresión y acciones defensivas disponibles. No mezclar métricas ausentes con ceros.
- Estimar contribución ofensiva/defensiva contextualizada por equipo, rival, posición y competición. Evitar sumar métricas correlacionadas como si fueran evidencia independiente.
- Definir reemplazo como el rendimiento esperado de un jugador disponible de la misma función dentro de la plantilla/mercado de minutos observado, no como un valor arbitrario universal. Si no hay sustituto comparable o suficientes minutos, marcar el impacto como no estimable.
- Convertir diferencia sobre reemplazo a goles esperados o diferencia de goles solo si se valida temporalmente contra partidos futuros; no traducir directamente a puntos de liga sin calibración.

### Impacto de ausencia

Para cada jugador:
`impacto = probabilidad_de_ausencia × minutos_esperados × contribución_por_minuto_sobre_reemplazo`

La probabilidad de ausencia y los minutos esperados deben proceder de un modelo separado y validado, o de estados de fuente con reglas conservadoras. Si solo existe una etiqueta `out` sin minutos/rol/sustituto fiable, el sistema puede marcar la baja, pero no inventar una magnitud numérica.

## 4. NBA — baloncesto

### Fuentes y límites conocidos

- BALLDONTLIE gratuito aporta calendario, jugadores y partidos; las estadísticas avanzadas y otros datos de rendimiento requieren planes de pago según la documentación revisada. No basta para valorar impacto individual.
- LUMA Basketball Research publica un API beta con ARC, LOKI, on/off, lineups, WOWY y box scores históricos. Su documentación anuncia clave gratuita y límites de uso; describe ARC como impacto en puntos por 100 posesiones y LOKI como rating predictivo. Es una **fuente candidata de investigación**, no proveedor aprobado: verificar estabilidad, método, licencia para mostrar/derivar datos, cobertura, IDs y disponibilidad de snapshots históricos antes de integrarla. Los releases congelados en GitHub declaran CC BY 4.0; no asumir que eso concede idénticos derechos sobre todo el API en vivo.
- No hay todavía un crosswalk interno validado entre `Match` y `provider_game_id`; no activar ingestión ni emparejar por fecha/nombre.

### Propuesta de estimación

- Separar contribución ofensiva y defensiva, usando posesiones/minutos y muestras de rotación.
- Priorizar métricas de impacto ajustado por compañeros/rivales (RAPM/ARC o equivalente) únicamente si se conoce la metodología, versión, corte temporal y licencia. Contrastar con box score, on/off y rol; on/off bruto por sí solo es muy ruidoso.
- Calcular reemplazo según jugadores de rotación disponibles en el mismo rol y minutos proyectados, con shrinkage hacia medias de posición/equipo cuando la muestra individual sea pequeña.
- Mantener ratings y calibración NBA independientes de SOC.
- No derivar impacto de lesión a partir de puntos por partido aislados: no reflejan defensa, creación, eficiencia, ritmo, compañeros ni sustituto.

## 5. Evaluación y controles obligatorios

Antes de guardar cualquier peso utilizable:
1. Construir dataset con IDs, minutos/posesiones y disponibilidad temporal auditables.
2. Usar walk-forward cronológico por fecha; nunca partición aleatoria de filas para validar predicción temporal.
3. Ajustar parámetros y shrinkage solo en train; mantener holdout OOS intacto.
4. Comparar contra baselines simples: media de posición/equipo, minutos/rol y rating de equipo sin ajuste individual.
5. Reportar cobertura, tasa de ausencia desconocida, error, calibración e intervalos por deporte/competición/posición. Informar tamaños de muestra y segmentos insuficientes.
6. Ejecutar pruebas de lookahead, duplicados, cambios de equipo, jugador homónimo, sustituto ausente, estado desconocido, actualización post-kickoff y fuente sin cobertura.
7. Versionar dataset, proveedor, normalizador, features, parámetros y fecha de corte. Un cambio de fuente o definición crea una nueva versión.
8. Mantener los impactos en shadow/offline hasta cumplir los gates OOS ya establecidos para WolfEdge y recibir activación manual explícita.

## 6. Política de abstención

Devolver `unknown / not_estimable` y no ajustar el pronóstico cuando:
- no hay cobertura confirmada para la liga/temporada;
- falta ID canónico o el crosswalk es ambiguo;
- no se conocen minutos/rol o no hay muestra mínima;
- la actualización es posterior al corte;
- no se puede identificar un reemplazo comparable;
- el estado de lesión es desconocido o la fuente no ha publicado el informe;
- las fuentes discrepan sin una regla de precedencia documentada.

La UI debe distinguir «sin lesiones reportadas», «fuente sin cobertura», «informe no disponible» y «jugador confirmado fuera». No son equivalentes.

## 7. Siguiente implementación propuesta

1. Auditar esquema y cobertura actual de player stats/lineups API-Football en staging, sin llamadas al proveedor.
2. Diseñar un contrato SOC de observación jugador-partido y tests de temporalidad/identidad antes de crear migraciones.
3. Medir qué campos ya existen en `TeamStat`, `Match` y cualquier tabla de player stats; no duplicar datos ni crear columnas especulativas.
4. Prototipar el baseline SOC solo con histórico ya almacenado y con una muestra cuantificada.
5. Evaluar LUMA y otras fuentes NBA con documentación/licencia/IDs antes de elegir proveedor o activar llamadas.
6. Solo después de demostrar cobertura y calidad, diseñar la migración y el modelo shadow. No modificar `player_values.json` todavía.

## Referencias

- API-Football documentación v3: https://www.api-football.com/documentation-v3
- API-Football precios/cobertura: https://www.api-football.com/pricing
- StatsBomb Open Data y condiciones: https://github.com/statsbomb/open-data
- Pelechrinis y Winston, *A Skellam Regression Model for Quantifying Positional Value in Soccer*: https://arxiv.org/abs/1807.07536
- LUMA Basketball Research developer documentation: https://lumahoops.org/developers
- BALLDONTLIE documentación: https://docs.balldontlie.io/
