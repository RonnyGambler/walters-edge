# WolfEdge — auditoría de límites de evaluación shadow P1

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** revisión estática de código y contratos; no se ejecutaron evaluaciones con datos reales.

## Objetivo

Separar con precisión qué evalúa hoy cada ruta SOC/NBA, qué controles temporales aplica y qué conclusiones todavía no permite. Esta auditoría no declara ventaja predictiva, calibración válida, rentabilidad ni preparación live.

## SOC — evaluación xG walk-forward

Código revisado: `backend/app/engine/soccer_walkforward.py`, `soccer_xg_data.py`, `soccer_score_model.py`.

Controles observados:
- El rango objetivo es explícito y cronológico; se detectan IDs de fixture duplicados, identidades ausentes, scores incompletos/malformados y equipos de otro deporte antes de aplicar el límite de evaluación.
- Los historiales de equipos y baseline de liga exigen fixtures finalizados antes del kickoff objetivo.
- Los TeamStat deben ser anteriores al cutoff por fecha y `updated_at`; se comprueba reciprocidad, localía, marcador, rival, proveedor y xG válido.
- La evaluación es read-only, no consulta proveedores, no activa calibración ni asigna stakes.

Límites:
- El label de resultado se toma del estado actual de `Match.home_score/away_score`; no hay vínculo a una observación inmutable de resultado ni política de revisión/corrección por versión.
- Brier y Log Loss describen el rendimiento de las probabilidades 1X2 en la muestra evaluada; no demuestran edge frente a mercado ni rentabilidad.
- El límite `max_fixtures` acota el conjunto válido evaluado. El reporte no sustituye una evaluación de cobertura/selección de muestra por liga y temporada.
- No hay resultados OOS reales adjuntos a esta revisión.

## SOC — evaluación de predicciones shadow persistidas

Código revisado: `backend/app/engine/soccer_shadow_evaluation.py`.

Controles observados:
- Valida probabilidades 1X2, outcome y cronología de cutoff/predicción/kickoff/settlement.
- Separa fechas completas en train y holdout; nunca divide una misma fecha entre ambos.
- Reporta Brier y Log Loss, breakdown por liga/temporada/versión y marca grupos pequeños.
- Requiere 300 observaciones de holdout para considerar suficiente la muestra y mantiene `activation_allowed=False`.

Límites:
- El estado es `descriptive_only`: esta función no entrena calibración ni prueba una mejora contra baseline/mercado.
- La partición temporal por fechas no constituye por sí sola walk-forward rolling-origin multi-fold.
- La validez del label depende de la evidencia de settlement disponible; actualmente el worker copia el resultado desde Match y no conserva una referencia de observación de fuente.

## NBA — eficiencia y walk-forward

Código revisado: `backend/app/engine/nba_efficiency_data.py`, `nba_walkforward.py`, `nba_model.py`.

Controles observados:
- Las observaciones de entrenamiento se limitan a versiones conocidas estrictamente antes del tipoff y a juegos previos al cutoff.
- Se elige la última versión conocida dentro del cutoff antes de filtrar estado/fecha, evitando resucitar una versión final obsoleta tras una corrección.
- Exige pares de equipos recíprocos, fechas coincidentes, puntos y posesiones válidos y muestras mínimas.
- El reporte conserva versiones de normalizador y se limita a errores de puntos.

Límites:
- El esquema de observaciones revisado no incluye localía/venue. El orden de equipos es determinista pero arbitrario y la ventaja de cancha queda neutral.
- Esta evaluación mide MAE/RMSE de puntos de equipo; no mide ganador, probabilidades 1X2, spread/total, calibración, edge de mercado ni stakes.
- Los labels objetivo utilizan la última versión disponible en la base al ejecutar la evaluación; no representan necesariamente el resultado «conocido al settlement» histórico. La distinción debe resolverse con el contrato de evidencia de resultados.
- NBA shadow collection sigue bloqueada hasta disponer de un mapping Match ↔ provider_game_id validado.

## Calibración separada por deporte

Código revisado: `backend/app/engine/sport_calibration.py`, `scripts/build_sport_calibration_candidates.py` y `README-CALIBRATION.md`.

Controles observados:
- NBA y SOC se procesan por separado y solo con la versión exacta de motor configurada para cada deporte.
- Se excluyen filas actualizadas en o después del kickoff.
- El split es cronológico por fecha completa; Platt se ajusta solo en train y el holdout permanece fuera del ajuste.
- Para elegibilidad exige al menos 300 observaciones OOS, procedencia versionada y mejora simultánea de Brier y Log Loss.
- Los candidatos se escriben `active=false` y en un directorio separado de los ficheros live.

Límites:
- No se ejecutó el script ni se generaron candidatos en esta auditoría.
- Los umbrales y checks automáticos no sustituyen revisión de cobertura, estabilidad por liga/temporada, drift, incertidumbre y comparación con baseline.
- La activación de calibración está expresamente fuera de esta etapa y requiere aprobación manual separada.

## Gates P1 pendientes

1. Resolver evidencia y política de labels SOC/NBA: observación de resultado, identidad namespaced, correcciones tardías, original-as-known y latest-approved.
2. Validar cobertura y calidad por proveedor, competición, temporada y equipo sin inferir cobertura a partir de ausencia de filas.
3. Definir rolling-origin/walk-forward folds y ventanas de embargo cuando sean necesarios; congelar protocolo antes de observar holdout.
4. Reportar métricas por deporte/mercado/competición/temporada/versión, intervalos de incertidumbre y tamaños efectivos; no mezclar mercados.
5. Comparar contra baselines simples y, cuando haya datos de mercado licenciados y versionados, evaluar calibración y valor incremental frente al mercado.
6. Mantener NBA en métricas de puntos hasta que venue, mapping de fixture y datos suficientes permitan evaluar probabilidades de resultado por separado.
7. Exigir evidencia OOS reproducible, revisión y aprobación antes de activar calibración o conectar modelos a cualquier ruta live.

## Alcance multideporte

WolfEdge conserva su alcance aproximado de cinco deportes. SOC y NBA son prioridades temporales de desarrollo y aprendizaje; esta auditoría no descarta los demás deportes ni autoriza extrapolar parámetros entre ellos. Cada deporte y mercado necesitará sus propios contratos, datos, evaluación y calibración.

## No ejecutado

No se consultó base de datos real, no se ejecutaron evaluadores ni scripts de calibración, no se generaron predicciones, no se llamaron proveedores, no hubo backfill/créditos y no se modificaron runtime, ORM, schema, migraciones, activación, stakes ni deployment.
