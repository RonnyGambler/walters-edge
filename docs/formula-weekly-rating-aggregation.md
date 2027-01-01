# Corrección de ratings semanales — fórmula NBA/Soccer

Rama: `formula-weekly-aggregation-main` (propuesta para `main`).

## Problema

`ratings_asof()` agrupaba partidos por semana ISO, pero guardaba una sola estimación por equipo en un diccionario. Cuando un equipo jugaba más de un partido en la misma semana —frecuente en NBA— cada partido sobrescribía la estimación anterior. El rating semanal dependía así del último encuentro iterado, no de todos los resultados disponibles antes del corte.

## Cambio

Cada partido aporta una estimación de rating para local y visitante. Para cada equipo se promedian todas las estimaciones de esa semana y se aplica una sola actualización de la mezcla semanal existente (`blend=0.90`). Se preservan el corte temporal estricto `d < t`, el HFA, el clipping y la frecuencia semanal. No se modifican coeficientes ni se ajustan parámetros con resultados futuros.

La conversión logística de `|delta|` se extrae a `probability_from_delta()` para que motor y calibrador compartan la misma función. La transformación matemática es equivalente a la expresión inline previa; no constituye por sí sola una recalibración.

## Validación

Se añade una regresión NBA con dos partidos del mismo equipo en la misma semana y rivales distintos. El resultado esperado es la media de las dos estimaciones, no el valor del último partido. La prueba es sintética/offline; no afirma rendimiento OOS ni rentabilidad.

## Límites

No se cambian stakes, activación de calibración, umbrales, datos de producción ni otros deportes. No se hace merge ni despliegue. La integración a `main` queda condicionada a CI y revisión del diff.
