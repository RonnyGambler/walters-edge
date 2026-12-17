import argparse, csv, datetime as dt, os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, ROOT)
import tests._shims  # noqa: E402,F401
from app.engine import calibration as cal  # noqa: E402

OUT = os.path.join(ROOT, "app", "engine", "calibration.json")


def load(a):
    if a.db:
        from app.db import SessionLocal
        from app.models import ModelPrediction
        from sqlalchemy import select
        with SessionLocal() as db:
            q = select(ModelPrediction).where(ModelPrediction.result.in_(("win", "loss")), ModelPrediction.p_raw.is_not(None)).order_by(ModelPrediction.match_date)
            return [(r.match_date.date(), r.p_raw, int(r.result == "win")) for r in db.scalars(q)]
    return sorted((dt.date.fromisoformat(r["date"]), float(r["p_raw"]), int(r["y"])) for r in csv.DictReader(open(a.csv, encoding="utf-8")))


def fit(p, y):
    try:
        import numpy as np
        from sklearn.linear_model import LogisticRegression
        m = LogisticRegression(C=1e6, max_iter=1000).fit(np.array([[cal.logit(x)] for x in p]), y)
        return float(m.coef_[0][0]), float(m.intercept_[0])
    except ImportError:
        return cal.fit_platt(p, y)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--csv")
    g.add_argument("--db", action="store_true")
    ap.add_argument("--block", type=int, default=14)
    ap.add_argument("--min-train", type=int, default=200)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    d = load(a)
    raw, calp, ys, t0 = [], [], [], d[0][0] if d else None
    i = 0
    while d and t0 <= d[-1][0]:
        t1 = t0 + dt.timedelta(days=a.block)
        tr = [x for x in d if x[0] < t0]
        bl = [x for x in d if t0 <= x[0] < t1]
        if len(tr) >= a.min_train and bl and 0 < sum(x[2] for x in tr) < len(tr):
            A, B = fit([x[1] for x in tr], [x[2] for x in tr])
            for _, p, y in bl:
                raw.append(p); calp.append(cal.sigmoid(A * cal.logit(p) + B)); ys.append(y)
        t0 = t1
        i += 1
    n = len(ys)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    if n < 100:
        cal.save_params({"A": 1.0, "B": 0.0, "active": False, "n": n, "trained_at": now, "metrics": {}, "reason": "out-of-sample insuficiente (%d)" % n}, a.out)
        print("active=false: out-of-sample insuficiente (%d)" % n)
        return 2
    m = {"brier_before": cal.brier(raw, ys), "brier_after": cal.brier(calp, ys), "logloss_before": cal.log_loss(raw, ys), "logloss_after": cal.log_loss(calp, ys), "n_oos": n}
    ok = cal.should_activate(m["brier_before"], m["brier_after"], m["logloss_before"], m["logloss_after"])
    A, B = fit([x[1] for x in d], [x[2] for x in d])
    if A <= 0:
        ok = False
        print("A<=0: p_raw no tiene señal predictiva")
    print("OOS n=%d  Brier %.4f -> %.4f  log-loss %.4f -> %.4f" % (n, m["brier_before"], m["brier_after"], m["logloss_before"], m["logloss_after"]))
    cal.save_params({"A": A, "B": B, "active": bool(ok), "n": n, "trained_at": now, "metrics": m, "reason": "mejora" if ok else "no mejora: usa p_raw"}, a.out)
    print("active=%s A=%.4f B=%.4f" % (str(ok).lower(), A, B))
    return 0


if __name__ == "__main__":
    sys.exit(main())
