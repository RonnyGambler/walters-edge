"""Calibración de probabilidades (Platt) y guardrails de Edge. Módulo PURO: solo biblioteca estándar. La calibración live se aísla por deporte y versión.

Flujo en producción:
    p_raw  = sigmoid(1.702 * |Delta| / sd) (WaltersCore; sd por deporte)
    p_cal  = sigmoid(A * logit(p_raw) + B)   con parámetros independientes por deporte
    edge   = p_cal − p_implied_novig
El Delta es solo una señal direccional y de ranking; lo que se compara con la casa es p_cal.

sklearn NO se importa aquí: solo lo usa scripts/walkforward_calibrate.py.
"""
from __future__ import annotations

import json
import math
import os
from typing import Iterable, Optional, Sequence

EPS = 1e-6
PRODUCTION_ENGINE_VERSION = "walters-core-v2"  # rating freshness/sample gates and shared odds snapshot policy changed
MIN_VERSIONED_CALIBRATION_ROWS = 300
DEFAULT_PATH = os.environ.get("CALIBRATION_FILE") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "calibration.json")
# Until the dedicated NBA/SOC models are connected to the live pipeline, both
# sports use the current WaltersCore version but have separate calibration files.
SPORT_ENGINE_VERSIONS = {sport: PRODUCTION_ENGINE_VERSION for sport in ("NBA", "SOC", "NFL", "MLB", "NHL")}
SPORT_CALIBRATION_DIR = os.environ.get("SPORT_CALIBRATION_DIR") or os.path.dirname(DEFAULT_PATH)

# --- guardrails (puntos porcentuales de probabilidad) ---
MIN_EDGE = 5.5
OUTLIER_EDGE = 13.0                    # edge >= 13 % => "outlier / posible error de datos": NO se apuesta, se registra
EDGE_TABLE = [(11.0, 2.0), (9.0, 1.5), (7.0, 1.0), (5.5, 0.5)]
MAX_UNITS = 3.0                        # techo absoluto: 3 % del bankroll
CUP_MAX_UNITS = 1.0
KELLY_FRACTION = 0.15

DEFAULT_PARAMS = {"A": 1.0, "B": 0.0, "active": False, "n": 0, "trained_at": None, "metrics": {}, "reason": "sin calibración entrenada"}


# ------------------------------------------------------------------ matemáticas básicas
def clip(p: float, eps: float = EPS) -> float:
    return min(1.0 - eps, max(eps, float(p)))


def logit(p: float) -> float:
    p = clip(p)
    return math.log(p / (1.0 - p))


def sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def probability_from_delta(delta: float, sd: float) -> float:
    """Convierte |delta| a probabilidad raw con la misma logística del motor de producción."""
    delta, sd = abs(float(delta)), float(sd)
    if not math.isfinite(delta) or not math.isfinite(sd) or sd <= 0:
        raise ValueError("delta debe ser finito y sd debe ser finito y > 0")
    return sigmoid(1.702 * delta / sd)


def brier(probs: Sequence[float], ys: Sequence[int]) -> float:
    return sum((p - y) ** 2 for p, y in zip(probs, ys)) / max(len(ys), 1)


def log_loss(probs: Sequence[float], ys: Sequence[int]) -> float:
    return -sum(y * math.log(clip(p)) + (1 - y) * math.log(1 - clip(p)) for p, y in zip(probs, ys)) / max(len(ys), 1)


def activation_metrics_ok(metrics: dict) -> bool:
    """Require finite, physically valid OOS metrics and improvement in both scores."""
    if not isinstance(metrics, dict):
        return False
    values = [metrics.get(key) for key in (
        "brier_before", "brier_after", "logloss_before", "logloss_after",
    )]
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        for value in values
    ):
        return False
    brier_before, brier_after, logloss_before, logloss_after = map(float, values)
    if not (0 <= brier_before <= 1 and 0 <= brier_after <= 1
            and logloss_before >= 0 and logloss_after >= 0):
        return False
    return should_activate(brier_before, brier_after, logloss_before, logloss_after)


# ------------------------------------------------------------------ parámetros
def load_params(path: Optional[str] = None) -> dict:
    """Lee calibration.json. Si no existe o es inválido => calibración INACTIVA (A=1, B=0)."""
    path = path or DEFAULT_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("calibration file must contain a JSON object")
        raw_a, raw_b = d.get("A"), d.get("B")
        raw_active = d.get("active", False)
        raw_metrics = d.get("metrics", {})
        if (
            isinstance(raw_a, bool) or not isinstance(raw_a, (int, float))
            or isinstance(raw_b, bool) or not isinstance(raw_b, (int, float))
            or not isinstance(raw_active, bool)
            or not isinstance(raw_metrics, dict)
        ):
            raise ValueError("calibration parameters have invalid types")
        A, B = float(raw_a), float(raw_b)
        if not (math.isfinite(A) and math.isfinite(B)) or A <= 0:
            raise ValueError("A debe ser > 0 y finito")
        out = dict(DEFAULT_PARAMS)
        out.update({k: d.get(k, out.get(k)) for k in ("n", "trained_at", "metrics", "reason", "provenance", "eligible_for_admin_activation", "sport", "engine_version")})
        out.update({"A": A, "B": B, "active": raw_active})
        if out["active"]:
            valid_provenance = (activation_provenance_ok_for_sport(d, d.get("sport"))
                                if d.get("sport") else activation_provenance_ok(d))
            if not valid_provenance:
                out["active"] = False
                out["reason"] = "calibración inactiva: falta procedencia versionada del motor vigente"
            else:
                metrics = out.get("metrics") or {}
                if not activation_metrics_ok(metrics):
                    out["active"] = False
                    out["reason"] = "calibración inactiva: métricas OOS ausentes, inválidas o sin mejora simultánea"
        return out
    except (OSError, ValueError, KeyError, TypeError):
        return dict(DEFAULT_PARAMS)


def production_engine_version(sport: str) -> str:
    key = str(sport or "").upper()
    if key not in SPORT_ENGINE_VERSIONS:
        raise ValueError(f"deporte sin versión de producción: {key}")
    return SPORT_ENGINE_VERSIONS[key]


def sport_calibration_path(sport: str) -> str:
    key = str(sport or "").upper()
    if key not in SPORT_ENGINE_VERSIONS:
        raise ValueError(f"deporte sin calibración soportada: {key}")
    return os.path.join(SPORT_CALIBRATION_DIR, f"calibration_{key.lower()}.json")


def activation_provenance_ok_for_sport(params: dict, sport: str) -> bool:
    key = str(sport or "").upper()
    if key not in SPORT_ENGINE_VERSIONS or not isinstance(params, dict):
        return False
    version = production_engine_version(key)
    provenance = params.get("provenance")
    return (
        params.get("sport") == key
        and params.get("engine_version") == version
        and isinstance(provenance, dict)
        and provenance.get("sport") == key
        and provenance.get("engine_version") == version
        and provenance.get("verified") is True
        and provenance.get("source") == "versioned_production_predictions"
        and isinstance(provenance.get("n_versioned"), int)
        and not isinstance(provenance.get("n_versioned"), bool)
        and provenance.get("n_versioned") >= MIN_VERSIONED_CALIBRATION_ROWS
        and isinstance(provenance.get("n_oos"), int)
        and not isinstance(provenance.get("n_oos"), bool)
        and provenance.get("n_oos") >= MIN_VERSIONED_CALIBRATION_ROWS
        and isinstance(params.get("metrics"), dict)
        and isinstance(params["metrics"].get("n_holdout"), int)
        and not isinstance(params["metrics"].get("n_holdout"), bool)
        and params["metrics"].get("n_holdout") == provenance.get("n_oos")
        and isinstance(params.get("n"), int)
        and not isinstance(params.get("n"), bool)
        and params.get("n") == provenance.get("n_versioned")
    )


def load_params_for_sport(sport: str, path: Optional[str] = None) -> dict:
    """Load only the requested sport/version calibration; mismatches fail closed."""
    key = str(sport or "").upper()
    version = production_engine_version(key)
    params = load_params(path or sport_calibration_path(key))
    if params.get("active") and not activation_provenance_ok_for_sport(params, key):
        params["active"] = False
        params["reason"] = f"calibración {key} inactiva: deporte o versión/procedencia incompatible"
    params.setdefault("sport", key)
    params.setdefault("engine_version", version)
    return params


def save_params_for_sport(params: dict, sport: str, path: Optional[str] = None) -> None:
    key = str(sport or "").upper()
    version = production_engine_version(key)
    if not isinstance(params, dict) or params.get("sport") != key or params.get("engine_version") != version:
        raise ValueError("el candidato no corresponde al deporte y versión solicitados")
    if params.get("active") and not activation_provenance_ok_for_sport(params, key):
        raise ValueError("procedencia de calibración por deporte no válida")
    save_params(params, path or sport_calibration_path(key))


def save_params(params: dict, path: Optional[str] = None) -> None:
    if not isinstance(params, dict):
        raise ValueError("calibration parameters must be a JSON object")
    if (
        isinstance(params.get("A"), bool) or not isinstance(params.get("A"), (int, float))
        or isinstance(params.get("B"), bool) or not isinstance(params.get("B"), (int, float))
        or not math.isfinite(float(params["A"])) or not math.isfinite(float(params["B"]))
        or float(params["A"]) <= 0
        or not isinstance(params.get("active", False), bool)
        or not isinstance(params.get("metrics", {}), dict)
    ):
        raise ValueError("calibration parameters have invalid types or values")
    if params.get("active"):
        provenance_ok = (
            activation_provenance_ok_for_sport(params, params.get("sport"))
            if params.get("sport") else activation_provenance_ok(params)
        )
        if not provenance_ok:
            raise ValueError("active calibration requires verified current-engine provenance")
        if not activation_metrics_ok(params.get("metrics")):
            raise ValueError("active calibration requires valid OOS metrics with simultaneous Brier and log-loss improvement")
    path = path or DEFAULT_PATH
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(params, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def apply_platt(p_raw: float, params: Optional[dict] = None) -> tuple:
    """Devuelve (p_cal, calibrated). Si la calibración no está activa, p_cal = p_raw y calibrated=False."""
    params = params if params is not None else load_params()
    if not params.get("active"):
        return clip(p_raw), False
    return sigmoid(params["A"] * logit(p_raw) + params["B"]), True


def fit_platt(probs: Sequence[float], ys: Sequence[int], iters: int = 100, l2: float = 1e-6) -> tuple:
    """Ajuste de Platt por Newton-Raphson (2 parámetros) sobre logit(p_raw). Alternativa sin sklearn (tests y respaldo)."""
    xs = [logit(p) for p in probs]
    n1 = sum(ys)
    n0 = len(ys) - n1
    if n1 == 0 or n0 == 0 or len(ys) < 10:
        raise ValueError("Se necesitan ≥10 resultados con ambas clases para ajustar Platt")
    t1, t0 = (n1 + 1.0) / (n1 + 2.0), 1.0 / (n0 + 2.0)          # objetivos suavizados de Platt
    ts = [t1 if y else t0 for y in ys]
    A, B = 1.0, 0.0
    for _ in range(iters):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for x, t in zip(xs, ts):
            p = sigmoid(A * x + B)
            d, w = p - t, max(p * (1 - p), 1e-9)
            g0 += d * x; g1 += d
            h00 += w * x * x; h01 += w * x; h11 += w
        g0 += l2 * (A - 1.0); h00 += l2; h11 += l2
        det = h00 * h11 - h01 * h01
        if abs(det) < 1e-12:
            break
        dA, dB = (h11 * g0 - h01 * g1) / det, (h00 * g1 - h01 * g0) / det
        A, B = A - dA, B - dB
        if abs(dA) < 1e-9 and abs(dB) < 1e-9:
            break
    return A, B


# ------------------------------------------------------------------ probabilidad implícita y edge
def no_vig_probs(prices: Iterable[float]) -> list:
    """Probabilidades implícitas sin margen (método de suma de probabilidades): (1/cuota) / Σ(1/cuota)."""
    raw = [1.0 / p for p in prices]
    tot = sum(raw)
    return [x / tot for x in raw]


def edge_pct(p_cal: Optional[float], p_implied_novig: Optional[float]) -> Optional[float]:
    if p_cal is None or p_implied_novig is None:
        return None
    return (p_cal - p_implied_novig) * 100.0


# ------------------------------------------------------------------ guardrails
def units_for_edge(edge: Optional[float], max_units: float = MAX_UNITS) -> float:
    """<5.5 → 0 · 5.5–7 → 0.5 · 7–9 → 1 · 9–11 → 1.5 · 11–13 → 2 · ≥13 → 0 (outlier). Techo `max_units` (≤3)."""
    if edge is None or edge < MIN_EDGE or edge >= OUTLIER_EDGE:
        return 0.0
    cap = min(float(max_units), MAX_UNITS)
    for lo, u in EDGE_TABLE:
        if edge >= lo:
            return min(u, cap)
    return 0.0


def stake_decision(edge: Optional[float], *, is_cup: bool = False, max_units: Optional[float] = None, rotation_risk: bool = False,
                   data_complete: bool = True, calibrated: bool = True, require_calibrated: bool = True,
                   odds: Optional[float] = None, p_cal: Optional[float] = None, bankroll: float = 0.0) -> dict:
    """Decisión final de stake. Devuelve dict con units, bet, flags (lista de motivos) y outlier."""
    flags: list = []
    cap = MAX_UNITS if max_units is None else min(float(max_units), MAX_UNITS)
    if is_cup:
        cap = min(cap, CUP_MAX_UNITS)
    outlier = edge is not None and edge >= OUTLIER_EDGE
    units = units_for_edge(edge, cap)
    if edge is None:
        flags.append("no_disponible: sin edge calculable")
    if outlier:
        flags.append("outlier: edge ≥ 13 % (posible error de datos); no se apuesta, queda para revisión")
    if not data_complete:
        units = 0.0; flags.append("datos_incompletos: dato crítico ausente")
    if require_calibrated and not calibrated:
        units = 0.0; flags.append("sin_calibracion: Platt inactivo, el edge no es fiable")
    if units and rotation_risk:                                   # riesgo de rotación: bajar unidades, nunca subir
        units = max(0.0, units - 0.5)
        flags.append("rotation_risk: -0.5u")
    if edge is not None and 0 < edge < MIN_EDGE:
        flags.append("edge < 5.5 %: no apostar")
    out = {"units": units, "bet": units > 0, "flags": flags, "outlier": bool(outlier), "max_units": cap,
           "amount": round(units * 0.01 * max(bankroll, 0.0), 2)}
    if odds and p_cal and odds > 1:                                # Kelly fraccional 15 %: solo recomendación, nunca > techo
        k = (p_cal * odds - 1) / (odds - 1)
        out["kelly_fraction_pct"] = round(max(0.0, min(k * KELLY_FRACTION * 100, cap)), 2)
    return out


def should_activate(brier_before: float, brier_after: float, ll_before: float, ll_after: float, min_gain: float = 0.0) -> bool:
    """La calibración solo se activa si mejora AMBAS métricas out-of-sample."""
    return (brier_before - brier_after) > min_gain and (ll_before - ll_after) > min_gain


def activation_provenance_ok(params: dict) -> bool:
    """Solo acepta calibración entrenada con predicciones versionadas del motor vigente."""
    provenance = params.get("provenance") if isinstance(params, dict) else None
    if not isinstance(provenance, dict):
        return False
    n = provenance.get("n_versioned")
    return (
        provenance.get("verified") is True
        and provenance.get("source") == "versioned_production_predictions"
        and provenance.get("engine_version") == PRODUCTION_ENGINE_VERSION
        and isinstance(n, int) and not isinstance(n, bool)
        and n >= MIN_VERSIONED_CALIBRATION_ROWS
    )
