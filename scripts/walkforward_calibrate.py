#!/usr/bin/env python3
"""Crea un candidato Platt OFFLINE; nunca activa apuestas automáticamente.

El modo --from-db usa exclusivamente predicciones liquidadas con engine_version
igual al motor vigente. El CSV usa un motor histórico y --synthetic solo sirve
para pruebas: ambos son exploratorios y no pueden habilitar apuestas.
El candidato se escribe en calibration_candidate.json; la activación requiere
procedencia versionada, al menos 300 filas y aprobación administrativa.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import math
import os
import random
import sys
from collections import defaultdict

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT); import tests._shims  # noqa: E402,F401
from app.engine import calibration as cal                       # noqa: E402
from app.engine.sport_calibration import split_by_date             # noqa: E402
from app.providers.http_clients import get_sd                       # noqa: E402
from app.engine.walters import WaltersEngine                        # noqa: E402

OUT = os.path.join(ROOT, "app", "engine", "calibration_candidate.json")


def read_csv(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                rows.append({"date": dt.date.fromisoformat(r["date"]), "sport": r["sport"], "home": r["home"], "away": r["away"],
                             "hs": float(r["home_score"]), "as": float(r["away_score"]), "neutral": r.get("neutral", "0") in ("1", "true", "True"),
                             "line": float(r["house_margin"])})
            except (KeyError, ValueError):
                continue                                          # fila sin línea real o dato inválido: se descarta, no se inventa
    return sorted(rows, key=lambda x: x["date"])


def walk_forward(rows, block_days=14, min_train=150):
    """Devuelve [(fecha, p_raw, y)] out-of-sample."""
    out = []
    by_sport = defaultdict(list)
    for r in rows:
        by_sport[r["sport"]].append(r)
    for sport, gs in by_sport.items():
        # Proyecto: calibración independiente solo para fútbol y NBA.
        if sport not in {"NBA", "SOC"}:
            continue
        start = gs[0]["date"]
        cur = start + dt.timedelta(days=block_days * 3)
        end = gs[-1]["date"]
        while cur <= end:
            nxt = cur + dt.timedelta(days=block_days)
            train = [(g["home"], g["away"], g["hs"] - g["as"], g["neutral"], g["date"]) for g in gs]
            hist = WaltersEngine.games_before(train, cur)                     # estrictamente anteriores al bloque
            block = [g for g in gs if cur <= g["date"] < nxt]
            if len(hist) >= min_train and block:
                ratings, hfa = WaltersEngine.power_ratings(train, sport, as_of=cur)
                for g in block:
                    if g["home"] not in ratings or g["away"] not in ratings:
                        continue
                    margin = ratings[g["home"]] - ratings[g["away"]] + (0.0 if g["neutral"] else hfa)
                    delta = margin - g["line"]
                    if delta == 0:
                        continue
                    side_home = delta > 0
                    actual = (g["hs"] - g["as"]) - g["line"]            # >0: el local cubre
                    if actual == 0:
                        continue                                         # push
                    y = int((actual > 0) == side_home)
                    # El pipeline operativo usa walters_core.evaluate:
                    # calibration.probability_from_delta(delta, get_sd(sport)).
                    p_raw = cal.probability_from_delta(abs(delta), get_sd(sport))
                    out.append((g["date"], p_raw, y))
            cur = nxt
    return sorted(out)


def synthetic(n=3000, seed=7):
    rnd = random.Random(seed)
    out = []
    d0 = dt.date(2024, 1, 1)
    for i in range(n):
        p_true = rnd.uniform(0.50, 0.58)
        p_raw = min(0.95, p_true + rnd.uniform(0.05, 0.30))            # modelo sobreconfiado, como el real (edges 15–30 %)
        out.append((d0 + dt.timedelta(days=i // 6), p_raw, int(rnd.random() < p_true)))
    return out


def from_db():
    from app.db import SessionLocal
    from app.models import ModelPrediction
    from sqlalchemy import select
    with SessionLocal() as db:
        rows = db.scalars(select(ModelPrediction).where(ModelPrediction.result.in_(("win", "loss")), ModelPrediction.p_raw.is_not(None),
                          ModelPrediction.engine_version == cal.PRODUCTION_ENGINE_VERSION).order_by(ModelPrediction.match_date)).all()
        return [(r.match_date.date(), r.p_raw, int(r.result == "win")) for r in rows]


def fit(probs, ys):
    try:
        import numpy as np
        from sklearn.linear_model import LogisticRegression
        X = np.array([[cal.logit(p)] for p in probs])
        lr = LogisticRegression(C=1e6, solver="lbfgs", max_iter=1000).fit(X, ys)
        return float(lr.coef_[0][0]), float(lr.intercept_[0]), "sklearn.LogisticRegression"
    except ImportError:
        A, B = cal.fit_platt(probs, ys)
        return A, B, "fit_platt (puro)"


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--csv"); g.add_argument("--from-db", action="store_true"); g.add_argument("--synthetic", action="store_true")
    ap.add_argument("--block-days", type=int, default=14)
    ap.add_argument("--min-oos", type=int, default=300, help="mínimo de predicciones out-of-sample para entrenar")
    ap.add_argument("--out", default=OUT, help="archivo candidato; por defecto nunca sobrescribe calibration.json")
    a = ap.parse_args()

    preds = synthetic() if a.synthetic else from_db() if a.from_db else walk_forward(read_csv(a.csv), a.block_days)
    n = len(preds)
    print(f"Predicciones out-of-sample: {n}")
    # El runtime actual comparte una única calibración entre NBA y SOC.
    # Hasta que el runtime cargue parámetros por deporte, el pool mixto de DB
    # es útil para análisis, pero NO puede habilitar activación administrativa.
    source = "shared_engine_multi_sport_predictions" if a.from_db else ("legacy_csv_walkforward" if a.csv else "synthetic_test_data")
    provenance = {"source": source, "verified": False, "engine_version": cal.PRODUCTION_ENGINE_VERSION if a.from_db else None,
                  "n_versioned": 0}
    if n < a.min_oos:
        cal.save_params({"A": 1.0, "B": 0.0, "active": False, "n": n, "trained_at": dt.datetime.now(dt.timezone.utc).isoformat(), "metrics": {},
                         "provenance": provenance, "reason": f"datos insuficientes ({n} < {a.min_oos})"}, a.out)
        print(f"INACTIVA: datos insuficientes ({n} < {a.min_oos}). No se calibra."); return 2
    tr, te = split_by_date(preds, 0.6)
    if not tr or not te:
        cal.save_params({"A": 1.0, "B": 0.0, "active": False, "n": n,
                         "trained_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                         "metrics": {}, "provenance": provenance,
                         "reason": "fechas insuficientes para separar train/holdout"}, a.out)
        print("INACTIVA: fechas insuficientes para separar train/holdout.")
        return 2
    A, B, how = fit([p for _, p, _ in tr], [y for _, _, y in tr])
    pt, yt = [p for _, p, _ in te], [y for _, _, y in te]
    pc = [cal.sigmoid(A * cal.logit(p) + B) for p in pt]
    m = {"brier_before": cal.brier(pt, yt), "brier_after": cal.brier(pc, yt), "logloss_before": cal.log_loss(pt, yt), "logloss_after": cal.log_loss(pc, yt),
         "n_train": len(tr), "n_holdout": len(te), "method": how, "hit_rate_holdout": sum(yt) / len(yt)}
    print(f"Hold-out ({len(te)}): Brier {m['brier_before']:.4f} → {m['brier_after']:.4f} | log-loss {m['logloss_before']:.4f} → {m['logloss_after']:.4f}")
    metrics_ok = cal.should_activate(m["brier_before"], m["brier_after"], m["logloss_before"], m["logloss_after"])
    provenance_ok = cal.activation_provenance_ok({"provenance": provenance})
    A2, B2, _ = fit([p for _, p, _ in preds], [y for _, _, y in preds])           # candidato final con todo el OOS
    eligible = bool(metrics_ok and provenance_ok)
    if eligible:
        reason = "hold-out mejora ambas métricas; requiere activación manual"
    elif a.from_db:
        reason = "no elegible: NBA y SOC comparten calibración runtime; requiere selector y parámetros independientes por deporte"
    else:
        reason = "no elegible: requiere métricas mejores y procedencia de producción compatible"
    params = {"A": A2, "B": B2, "active": False, "n": n, "trained_at": dt.datetime.now(dt.timezone.utc).isoformat(),
              "metrics": m, "provenance": provenance, "eligible_for_admin_activation": eligible, "reason": reason}
    cal.save_params(params, a.out)
    print(f"A={A2:.4f} B={B2:.4f}  ({how})")
    print("CANDIDATO ELEGIBLE: revisar y activar desde admin" if eligible else "CANDIDATO INACTIVO: métricas o procedencia insuficientes; el backend no recomendará apuestas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
