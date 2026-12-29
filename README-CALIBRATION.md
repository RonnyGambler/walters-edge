# Calibración de WolfEdge (Platt + guardrails)

**Qué cambió:** el Delta de Walters ya NO se interpreta como probabilidad. `p_raw = sigmoid(1.702·|Delta|/sd)` se calibra con Platt
(`p_cal = sigmoid(A·logit(p_raw) + B)`, parámetros en `calibration_nba.json` o `calibration_soc.json`) y `edge = p_cal − p_implícita sin margen`.
**Sin calibración activa el backend no recomienda apuestas** (`CALIBRATION_REQUIRED=true` por defecto). Es intencional.

**Importante sobre compatibilidad:** `GET /api/admin/calibration` y sus acciones globales `/activate` y `/deactivate` se conservan solo para el flujo heredado basado en `CALIBRATION_FILE`; no controlan el pipeline WaltersCore live. Para NBA y SOC, usa exclusivamente `/api/admin/calibration/sports/{sport}` y sus acciones. El estado global se devuelve marcado como `legacy_global_not_used_by_live_walterscore`.

En `ModelPrediction`, `line` siempre representa la línea del lado seleccionado: hándicap home para `side=home` y hándicap away para `side=away`. `OddsSnap.line` conserva la convención relativa al local. El escritor versionado normaliza esta diferencia antes de persistir y la liquidación suma margen del equipo seleccionado + línea seleccionada.

## Pasos exactos
```bash
# 1) dependencias SOLO para entrenar (offline)
cd backend && pip install -r requirements.txt

# 2) aplicar migraciones; nuevas predicciones guardan la versión del motor
alembic upgrade head

# 3a) CSV legado: análisis exploratorio, no elegible para activar apuestas
python ../scripts/walkforward_calibrate.py --csv partidos.csv --block-days 14
# 3b) generar candidatos separados NBA y SOC desde predicciones liquidadas/versionadas
python ../scripts/build_sport_calibration_candidates.py  # salida segura: app/engine/calibration_candidates/
# 3c) evaluar SOC 1X2 shadow con holdout cronológico (solo descriptivo)
python ../scripts/evaluate_soccer_shadow.py --train-fraction 0.7 --min-group 30
# (prueba sintética: python ../scripts/walkforward_calibrate.py --synthetic; nunca elegible)

# 4) revisar los candidatos separados en backend/app/engine/calibration_candidates/:
#    calibration_candidate_nba.json y calibration_candidate_soc.json.
#    Nunca se sobrescriben los archivos live calibration_nba.json/calibration_soc.json.
#    deporte, versión, procedencia, >=300 observaciones holdout OOS verificadas (no 300 filas totales), train/holdout cronológico (los coeficientes se ajustan solo con train; holdout queda intacto para evaluación),
#    Brier y log-loss. Los candidatos siempre se escriben active=false y en una carpeta separada; no alteran los archivos live. Tras la revisión y aprobación operativa, copiar manualmente solo el candidato aprobado al archivo live correspondiente antes de usar el endpoint de activación. El evaluador SOC shadow informa Brier y log-loss OOS; no calibra ni activa. Se requieren al menos 300 observaciones holdout para considerar suficiente la muestra; los grupos por liga/temporada/versión con menos de 30 filas se marcan como baja muestra. Las métricas son descriptivas y no prueban edge por sí solas.
# 5) consultar estado y activar manualmente solo el deporte elegible:
#    GET  /api/admin/calibration/sports/NBA
#    POST /api/admin/calibration/sports/NBA/activate
#    GET  /api/admin/calibration/sports/SOC
#    POST /api/admin/calibration/sports/SOC/activate
#    Para desactivar: POST /api/admin/calibration/sports/{NBA|SOC}/deactivate
```
`ModelPrediction.engine_version` identifica la versión que generó cada probabilidad. El runtime carga `calibration_nba.json` o `calibration_soc.json` según el deporte; nunca usa la calibración del otro. La versión actual del pipeline WaltersCore es compartida (`walters-core-v2`), pero los parámetros Platt ya se almacenan y validan por deporte. NFL, MLB y NHL permanecen sin calibración aislada y no deben recomendar apuestas hasta que se preparen y validen sus propios candidatos. Los modelos experimentales `nba-efficiency-pace-v1` y `soccer-poisson-xg-v1` aún no están conectados a la ruta live. Las filas anteriores a la migración, sin versión, no sirven para activar Platt. El generador solo admite predicciones cuyo `updated_at` sea estrictamente anterior al kickoff (`match_date`); las filas corregidas o escritas después del inicio se excluyen para evitar fuga temporal. `SPORT_CALIBRATION_DIR` puede señalar un directorio persistente; por defecto se usa el directorio de `CALIBRATION_FILE`. En Render el disco es efímero: configura un disco persistente. La activación administrativa comprueba deporte, versión, procedencia, al menos 300 observaciones OOS en holdout (con coincidencia entre n_oos y n_holdout) y métricas hold-out.

## Guardrails
| Edge | Stake |
|---|---|
| < 5.5 % | no apostar |
| 5.5–7 % | 0.5u · 7–9 % → 1u · 9–11 % → 1.5u · 11–12 % → 2u |
| 12–13 % | 2u |
| ≥ 13 % | **outlier / posible error de datos**: 0u, queda registrado en `model_predictions` |
La escala live actual llega a 2u; techo absoluto de código 3u. Copas/supercopas máx. 1u; `rotation_risk` resta 0.5u; Kelly 15 % solo referencia, nunca sobre el techo.
Dato crítico ausente (clima al aire libre, xG en fútbol, línea real, cuotas) ⇒ `data_completeness=False` ⇒ fuera de Top 5 y Combinada.

## Anti-fuga de datos
`WaltersEngine.power_ratings(..., as_of=fecha)` usa solo partidos con fecha **estrictamente anterior** (test en `tests/test_calibration.py`).

El Top 5 solo acepta predicciones con stake positivo, actualizadas dentro de `odds_stale_minutes` y estrictamente antes del kickoff. La caché persistida del Top 5 expira con la misma ventana de frescura; si caduca, la API vuelve a calcular con predicciones vigentes en lugar de servir picks antiguos.

## Recolección shadow SOC
`app.engine.shadow_collection.collect_soccer_shadow_predictions` genera predicciones 1X2 inmutables para partidos SOC programados en las próximas 12 horas, usando únicamente xG verificado que ya estaba disponible en el momento de la ejecución. Guarda el corte temporal, IDs de fixtures históricos y proveedor en la procedencia; no consulta proveedores, no activa calibración y no escribe stakes ni predicciones live. Se programa cada 2 horas mediante Celery (`soc-shadow-2h`) o, en Render, con el endpoint autenticado `POST /api/cron/collect-soccer-shadow`.

El colector omite partidos sin baseline de liga o historial de ambos equipos suficiente y no reemplaza predicciones existentes para la misma versión de motor. La liquidación shadow SOC existente registra el resultado final posteriormente. **NBA no se recolecta automáticamente:** el esquema actual no ofrece una relación verificada entre `Match` y `provider_game_id`; se mantiene bloqueado hasta resolver esa identidad y el proveedor de datos.

## Copas y supercopas
Catálogo sin ids en `config/competitions.py`; `engine/competition_resolver.py` busca el id con `/leagues?search=<nombre>&type=cup`, filtra por país y lo cachea; si no se resuelve queda **inactiva**.
Neutral (home_advantage = 0): Community Shield, Supercopa de España, UEFA Super Cup y finales a partido único. LaLiga Hypermotion usa la Copa del Rey.
**Pendiente (honesto):** la ingesta de cuotas del pipeline todavía no incluye copas; hasta que un proveedor las cubra, sus picks son "no disponibles".

## Qué NO puedo prometer
Calibrar no crea ventaja: si el modelo no tiene valor real, la calibración lo mostrará (A≈0) y el sistema dejará de apostar. Con edges previos de 15–30 % lo esperable es que casi todo quede como outlier o sin edge.

## Motor `walters_core.py` (14 piezas) y parche de `cron`
`evaluate(m, market, odds, rl, rv, players, params)` devuelve p1…p14 (+ `p14` = fila lista para `model_predictions`). Umbrales únicos en `calibration.py` (outlier ≥ 13 %).
`p_raw = sigmoid(1.702·|Delta|/sd_deporte)` (aproximación logística de la normal; el Delta NO es probabilidad). Sin Platt activo `p_cal = p_raw` pero **no se apuesta** (`sin_calibracion`).
Fuentes: `walters_core.SRC` fija el orden primario→respaldo; `cascade()` aplica fallo→caché→`data_completeness=False`. No incluye clientes HTTP nuevos.
La persistencia de producción se centraliza en `engine.pipeline.Data.store`: valida el objeto completo, fija `engine_version`, normaliza `ModelPrediction.line` al lado seleccionado y guarda en una transacción por fixture. No insertes manualmente filas de `ModelPrediction` para calibración sin versión de motor y procedencia; esas filas quedan excluidas del conjunto elegible.

Walk-forward sobre predicciones históricas (`date,p_raw,y`): `python scripts/walkforward.py --csv preds.csv` (o `--db`).
