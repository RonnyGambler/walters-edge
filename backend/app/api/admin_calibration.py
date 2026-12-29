"""Endpoints admin de calibración: ver estado, activar/desactivar y ver Brier/log-loss del último entrenamiento.
El entrenamiento NO se hace aquí (scripts/walkforward_calibrate.py, offline); estos endpoints solo leen/ conmutan calibration.json."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth.dependencies import require_admin
from ..db import get_db
from ..engine import calibration as cal
from ..models import ModelPrediction

router = APIRouter(prefix="/api/admin/calibration", tags=["calibración"])


def _state(db: Session) -> dict:
    p = cal.load_params()
    settled = db.scalar(select(func.count()).select_from(ModelPrediction).where(ModelPrediction.result.in_(("win", "loss")))) or 0
    outliers = db.scalar(select(func.count()).select_from(ModelPrediction).where(ModelPrediction.outlier.is_(True))) or 0
    metrics = p.get("metrics") or {}
    eligible = bool(metrics) and cal.activation_provenance_ok(p) and cal.should_activate(
        metrics.get("brier_before", 9), metrics.get("brier_after", 9), metrics.get("logloss_before", 9), metrics.get("logloss_after", 9))
    return {"active": p["active"], "A": p["A"], "B": p["B"], "n_train": p["n"], "trained_at": p["trained_at"], "reason": p["reason"],
            "metrics": p["metrics"], "provenance": p.get("provenance"), "eligible_for_admin_activation": eligible,
            "file": cal.DEFAULT_PATH, "settled_predictions": settled, "outliers_logged": outliers,
            "scope": "legacy_global_not_used_by_live_walterscore",
            "live_scope": "sport_isolated",
            "live_endpoints": "/api/admin/calibration/sports/{NBA|SOC}",
            "note": "Este estado corresponde al archivo global heredado y no controla el pipeline WaltersCore live. Para NBA/SOC consulta y activa únicamente /sports/{sport}. Sin calibración aislada activa, el pipeline live mantiene stake cero."}


@router.get("")
def status(db: Session = Depends(get_db), _=Depends(require_admin)):
    return _state(db)


@router.get("/metrics")
def metrics(_=Depends(require_admin)):
    return cal.load_params()["metrics"] or {"detail": "sin entrenamiento todavía"}


@router.post("/activate")
def activate(db: Session = Depends(get_db), _=Depends(require_admin)):
    p = cal.load_params()
    if not cal.activation_provenance_ok(p):
        raise HTTPException(409, "No se activa: faltan al menos 300 predicciones liquidadas y versionadas del motor vigente.")
    m = p.get("metrics") or {}
    if not m or not cal.should_activate(m.get("brier_before", 9), m.get("brier_after", 9), m.get("logloss_before", 9), m.get("logloss_after", 9)):
        raise HTTPException(409, "La calibración no mejora Brier y log-loss out-of-sample: no se activa.")
    p["active"], p["reason"] = True, "activada por admin"
    cal.save_params(p)
    return _state(db)


@router.post("/deactivate")
def deactivate(db: Session = Depends(get_db), _=Depends(require_admin)):
    p = cal.load_params()
    p["active"], p["reason"] = False, "desactivada por admin"
    cal.save_params(p)
    return _state(db)


# Sport-isolated calibration endpoints. The legacy global endpoints above remain
# for compatibility, but the live WaltersCore pipeline consumes these files only.
def _sport_key(sport: str) -> str:
    key = str(sport or "").upper()
    if key not in ("NBA", "SOC"):
        raise HTTPException(404, "Deporte no soportado para calibración aislada (NBA|SOC).")
    return key


def _sport_state(db: Session, sport: str) -> dict:
    p = cal.load_params_for_sport(sport)
    settled = db.scalar(
        select(func.count()).select_from(ModelPrediction).where(
            ModelPrediction.sport == sport,
            ModelPrediction.engine_version == cal.production_engine_version(sport),
            ModelPrediction.result.in_(("win", "loss")),
        )
    ) or 0
    metrics = p.get("metrics") or {}
    eligible = (
        bool(metrics)
        and p.get("eligible_for_admin_activation") is True
        and cal.activation_provenance_ok_for_sport(p, sport)
        and cal.should_activate(
            metrics.get("brier_before", 9), metrics.get("brier_after", 9),
            metrics.get("logloss_before", 9), metrics.get("logloss_after", 9),
        )
    )
    return {
        "sport": sport, "engine_version": cal.production_engine_version(sport),
        "active": bool(p.get("active")), "A": p.get("A", 1.0), "B": p.get("B", 0.0),
        "n": p.get("n", 0), "metrics": metrics, "provenance": p.get("provenance"),
        "reason": p.get("reason"), "eligible_for_admin_activation": eligible,
        "file": cal.sport_calibration_path(sport), "settled_versioned_predictions": settled,
    }


@router.get("/sports/{sport}")
def sport_calibration_state(sport: str, _=Depends(require_admin), db: Session = Depends(get_db)):
    return _sport_state(db, _sport_key(sport))


@router.post("/sports/{sport}/activate")
def activate_sport_calibration(sport: str, db: Session = Depends(get_db), _=Depends(require_admin)):
    key = _sport_key(sport)
    path = cal.sport_calibration_path(key)
    p = cal.load_params(path)
    if p.get("eligible_for_admin_activation") is not True or not cal.activation_provenance_ok_for_sport(p, key):
        raise HTTPException(409, f"No se activa {key}: falta procedencia verificada y versionada para ese deporte.")
    metrics = p.get("metrics") or {}
    if not metrics or not cal.should_activate(
        metrics.get("brier_before", 9), metrics.get("brier_after", 9),
        metrics.get("logloss_before", 9), metrics.get("logloss_after", 9),
    ):
        raise HTTPException(409, f"No se activa {key}: no mejora Brier y log-loss fuera de muestra.")
    p["active"], p["reason"] = True, f"calibración {key} activada manualmente"
    cal.save_params_for_sport(p, key, path)
    return _sport_state(db, key)


@router.post("/sports/{sport}/deactivate")
def deactivate_sport_calibration(sport: str, db: Session = Depends(get_db), _=Depends(require_admin)):
    key = _sport_key(sport)
    path = cal.sport_calibration_path(key)
    p = cal.load_params_for_sport(key, path)
    p["active"], p["reason"] = False, f"calibración {key} desactivada manualmente"
    cal.save_params_for_sport(p, key, path)
    return _sport_state(db, key)
