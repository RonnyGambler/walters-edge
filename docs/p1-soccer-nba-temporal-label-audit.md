# SOC/NBA — auditoría de temporalidad y etiquetas de evaluación

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** auditoría estática del código actual; no se ejecutó evaluación con datos reales.

## Alcance

Se revisaron:
- `backend/app/engine/soccer_walkforward.py`
- `backend/app/engine/soccer_shadow_evaluation.py`
- `backend/app/engine/nba_walkforward.py`
- sus pruebas `test_soccer_walkforward.py`, `test_nba_walkforward.py` y `test_soccer_shadow_evaluation.py`.

Esta auditoría cubre Soccer y Basketball (NBA), sin ampliar el alcance a otros deportes.

## Hallazgos

### S1 — Soccer walk-forward usa el marcador mutable de Match como etiqueta

El evaluador selecciona `Match.status == "final"` y lee `Match.home_score/away_score` para calcular el outcome. Los features históricos tienen filtros de disponibilidad pre-kickoff, pero la etiqueta no referencia una observación inmutable ni una resolución aprobada.

**Riesgo:** una corrección posterior en Match puede cambiar retrospectivamente el Brier/Log Loss sin que el reporte identifique qué evidencia produjo el cambio.

**Gate:** bloquear la interpretación de métricas como evaluación histórica autoritativa hasta que la etiqueta se vincule a evidencia versionada y se declare la vista (`original-as-known` o `latest-approved`).

### S2 — NBA walk-forward usa la última observación disponible hoy como etiqueta histórica

El evaluador rankea observaciones por `observed_at DESC` para cada partido/equipo, elige la última versión y después aplica la ventana por `game_date` y `status == final`. Esto evita que una versión obsoleta dentro de la ventana se puntúe si la fecha/status se corrigió, pero la selección no está limitada por un `known_at` histórico.

**Riesgo:** una corrección capturada después del periodo evaluado puede entrar en una ejecución actual y modificar el target histórico. La prueba `test_walk_forward_uses_latest_observation_when_game_date_is_corrected` confirma la semántica de latest-current, no una reconstrucción as-of histórica.

**Gate:** etiquetar explícitamente el reporte como latest-current hasta que exista una consulta reproducible por `known_at` y una política de evidencia aprobada.

### S3 — SOC shadow evaluation valida tiempos de predicción, pero no el linaje del resultado

`validate_temporal_integrity` comprueba feature_cutoff y predicted_at antes del kickoff, y settled_at no antes del kickoff. `validate_observation` solo valida la forma de las probabilidades y el outcome textual.

**Riesgo:** la validez temporal de la predicción no demuestra que el resultado provenga de una fuente final válida, que corresponda a la semántica del mercado o que no haya sido corregido después.

**Gate:** separar validación de forecast temporal de validación de label/evidencia; ambos estados deben aparecer en el reporte y el rechazo debe ser explicable.

### S4 — Política de timestamps naive no está expresada igual en todos los lectores

Los evaluadores SOC/NBA convierten datetime naive a UTC. El lector histórico NBA y algunos contratos de ingesta requieren timestamps timezone-aware (documentado en auditoría previa).

**Riesgo:** una fecha naive puede interpretarse como UTC en una ruta y rechazarse en otra. El mismo registro puede tener resultados distintos según el punto de entrada.

**Gate:** contrato único de entrada. Recomendación: exigir timezone-aware en límites públicos/ingesta y permitir normalización naive→UTC solo en adaptadores de persistencia SQLite claramente identificados; nunca hacer esa conversión silenciosamente en un API de dominio.

### S5 — NBA ordena equipos de forma determinista, no por localía

El evaluador ordena provider_team_id y pasa el primero como argumento home y el segundo como away a `project_game`. El ajuste de home court es neutral y el reporte solo mide error de puntos.

**Riesgo:** no es una evaluación de ventaja local/visitante ni de probabilidades de ganador. No usarla para justificar mercados winner/spread/total.

**Gate:** mantener la métrica como precisión de puntos por equipo; habilitar métricas con localía solo con evidencia venue/home-away/neutral versionada.

## Controles ya presentes

- SOC y NBA limitan features históricos a observaciones anteriores al kickoff mediante sus lectores de datos.
- SOC walk-forward cuenta varias identidades/targets malformados antes de aplicar el límite de fixtures.
- NBA valida pares recíprocos, fechas consistentes y versiones del normalizador.
- SOC shadow evaluation mantiene particiones por fecha, no divide el mismo día entre train y holdout y nunca permite activación.
- Los evaluadores son stake-free y no hacen llamadas a proveedores.

Estos controles son valiosos, pero no resuelven la procedencia temporal de los labels.

## Matriz mínima de pruebas sintéticas antes de cambiar código

| Caso | SOC | NBA | Resultado esperado |
|---|---|---|---|
| Label corregido después de cutoff | Sí | Sí | original-as-known permanece idéntico |
| Corrección aprobada posterior | Sí | Sí | solo latest-approved cambia |
| Observación capturada después de known_at | Sí | Sí | excluida de la reconstrucción as-of |
| Mismo payload repetido | Sí | Sí | idempotencia |
| Mismo version key, hash distinto | Sí | Sí | conflicto, no overwrite |
| Dos fuentes con resultado discordante | Sí | Sí | abstención y motivo explícito |
| Fecha naive en API de dominio | Sí | Sí | rechazo explícito |
| Fecha naive devuelta por SQLite | Sí | Sí | normalización solo en adaptador DB |
| Resultado SOC con prórroga/penaltis ambiguos | Sí | — | abstención hasta semántica definida |
| NBA box score corregido sin cambiar ganador | — | Sí | no revisar outcome de ganador |
| NBA par de equipos con venue desconocido | — | Sí | no producir home/away metric |
| Resultado provisional/abandonado | Sí | Sí | no aceptar como final |

## Orden de remediación propuesto

1. Aprobar semántica de labels por mercado SOC/NBA y vistas históricas.
2. Diseñar una consulta de evidencia read-only con cutoff explícito y cobertura/estado.
3. Añadir pruebas unitarias sintéticas para as-of, correcciones y conflictos.
4. Integrar el lector en evaluadores sin alterar resultados legacy por defecto.
5. Comparar legacy vs evidence-backed en shadow/offline, explicando exclusiones.
6. Solo después de pruebas y aprobación, planificar writer/migración.

## No realizado

No se modificó código, ORM, schema, migraciones, predicciones, modelos activos, proveedor, datos, scheduler, endpoint ni despliegue. No se ejecutó backfill ni evaluación con datos reales. No se afirma rendimiento, edge ni rentabilidad.

## Aclaración adicional tras revisar los lectores de features

La auditoría distingue ahora explícitamente feature-side y target-side:

- **SOC features:** `load_verified_team_xg` y `load_verified_league_xg` filtran kickoff/fecha y `TeamStat.updated_at < cutoff`; verifican pares, score reconciliation, proveedor legacy API-Football y consistencia de venue/opponent. Es un control as-of útil para features, aunque sus labels siguen dependiendo de Match mutable.
- **NBA features:** `load_nba_team_efficiency` y `load_nba_league_efficiency` rankean versiones conocidas antes del cutoff (`observed_at < cutoff`) y luego aplican game_date/status; esto protege las features contra correcciones futuras. En contraste, `evaluate_nba_walk_forward` selecciona la última versión actual para los targets sin cutoff histórico.
- Por tanto, el hallazgo no es que los lectores de features filtren mal; el gap principal es la asimetría entre features históricas as-of y etiquetas históricas latest-current. El contrato de resultados debe cerrar esa asimetría sin debilitar los filtros existentes.
