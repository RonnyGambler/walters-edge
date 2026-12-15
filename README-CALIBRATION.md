# Calibración de WolfEdge (Platt + guardrails)

**Qué cambió:** el Delta de Walters ya NO se interpreta como probabilidad. `p_raw = Φ(Delta/sd)` se calibra con Platt
(`p_cal = sigmoid(A·logit(p_raw) + B)`, parámetros en `backend/app/engine/calibration.json`) y `edge = p_cal − p_implícita sin margen`.
**Sin calibración activa el backend no recomienda apuestas** (`CALIBRATION_REQUIRED=true` por defecto). Es intencional.

## Pasos exactos
```bash
# 1) dependencias SOLO para entrenar (offline)
cd backend && pip install -r requirements.txt

# 2a) con un CSV histórico (date,sport,home,away,home_score,away_score,neutral,house_margin)
python ../scripts/walkforward_calibrate.py --csv partidos.csv --block-days 14
# 2b) o con las predicciones ya liquidadas de tu BD (tras unas semanas de uso)
python ../scripts/walkforward_calibrate.py --from-db
# (prueba del script con datos sintéticos: --synthetic; NO es calibración real)

# 3) revisa la salida: Brier y log-loss antes/después en hold-out.
#    Si mejora ambas => calibration.json queda "active": true. Si no, "active": false y se dice claramente.
# 4) migración (tabla model_predictions + predictions.units a Float)
alembic upgrade head
# 5) activar/desactivar desde la API (admin): GET /api/admin/calibration · POST /api/admin/calibration/activate · /deactivate
```
En Render el disco es efímero: haz commit de `calibration.json` o apunta `CALIBRATION_FILE` a un disco persistente.

## Guardrails
| Edge | Stake |
|---|---|
| < 5.5 % | no apostar |
| 5.5–7 % | 0.5u · 7–9 % → 1u · 9–11 % → 1.5u · 11–12 % → 2u |
| ≥ 12 % | **outlier / posible error de datos**: 0u, queda registrado en `model_predictions` |
Techo 3u; copas/supercopas máx. 1u; `rotation_risk` resta 0.5u; Kelly 15 % solo referencia, nunca sobre el techo.
Dato crítico ausente (clima al aire libre, xG en fútbol, línea real, cuotas) ⇒ `data_completeness=False` ⇒ fuera de Top 5 y Combinada.

## Anti-fuga de datos
`WaltersEngine.power_ratings(..., as_of=fecha)` usa solo partidos con fecha **estrictamente anterior** (test en `tests/test_calibration.py`).

## Copas y supercopas
Catálogo sin ids en `config/competitions.py`; `engine/competition_resolver.py` busca el id con `/leagues?search=<nombre>&type=cup`, filtra por país y lo cachea; si no se resuelve queda **inactiva**.
Neutral (home_advantage = 0): Community Shield, Supercopa de España, UEFA Super Cup y finales a partido único. LaLiga Hypermotion usa la Copa del Rey.
**Pendiente (honesto):** la ingesta de cuotas del pipeline todavía no incluye copas; hasta que un proveedor las cubra, sus picks son "no disponibles".

## Qué NO puedo prometer
Calibrar no crea ventaja: si el modelo no tiene valor real, la calibración lo mostrará (A≈0) y el sistema dejará de apostar. Con edges previos de 15–30 % lo esperable es que casi todo quede como outlier o sin edge.
