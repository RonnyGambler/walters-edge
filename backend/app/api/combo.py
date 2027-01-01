"""GET /api/combo?date=  (requiere login). Usa el pool validado del Top 5 con cuotas reales; no hay cuotas estimadas."""
from __future__ import annotations

import datetime as dt
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auth.dependencies import require_auth
from ..config import settings
from ..db import get_db
from ..engine.combo import legs_from_pool, select_combo
from ..engine.top5 import Top5Selector
from ..models import ComboHistory
from .top5 import build_candidates, day_window

router = APIRouter()


def compute_combo(db: Session, date_str: str, tz: float = 0.0) -> dict:
    d0, d1 = day_window(date_str, tz)
    r = Top5Selector(hours=settings.top5_hours).select(build_candidates(db, d0, d1), min_edge=3.0)
    out = select_combo(legs_from_pool(r.pool))
    out.update({"date": date_str, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "disclaimer": "Ninguna combinada es segura. Cuotas reales del proveedor; confírmalas antes de apostar. La app no coloca apuestas."})
    return out


@router.get("/api/combo")
def get_combo(date: Optional[str] = None, tz: float = 0.0, user=Depends(require_auth), db: Session = Depends(get_db)):
    ds = date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    try:
        dt.date.fromisoformat(ds)
    except ValueError:
        raise HTTPException(400, "date debe ser YYYY-MM-DD")
    return compute_combo(db, ds, tz)


def store_combo(db: Session, date_str: str, *, commit: bool = True) -> dict:
    """Persist a combo snapshot; commit=False leaves transaction ownership to the caller."""
    payload = compute_combo(db, date_str)
    db.add(ComboHistory(date=date_str, n_legs=(payload["combo"] or {}).get("n_legs", 0), payload=payload))
    db.flush()
    if commit:
        db.commit()
    return payload
