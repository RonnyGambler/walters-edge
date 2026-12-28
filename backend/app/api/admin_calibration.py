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
            "note": "Sin calibración activa el backend NO recomienda apuestas (CALIBRATION_REQUIRED=true)."}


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
