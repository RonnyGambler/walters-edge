#!/usr/bin/env python3
"""Informativo: sd empírica del margen final por deporte. No modifica código.
Fuentes: CSV scripts/data/margins.csv (sport,margin) o tabla matches (sync SQLAlchemy, DATABASE_URL)."""
import csv
import os
import statistics as st
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "backend"))


def from_csv():
    p = os.path.join(HERE, "data", "margins.csv")
    if not os.path.exists(p):
        return None
    d = defaultdict(list)
    for r in csv.DictReader(open(p, newline="")):
        d[r["sport"].lower()].append(float(r["margin"]))
    return d


def from_db():
    if not os.environ.get("DATABASE_URL"):
        return None
    try:
        from sqlalchemy import select
        from app.db import session_scope
        from app.models import Match
        d = defaultdict(list)
        with session_scope() as db:
            for m in db.scalars(select(Match).where(Match.home_score.is_not(None))):
                d[m.sport.lower()].append(float(m.home_score - m.away_score))
        return d
    except Exception as e:  # noqa: BLE001
        print("BD no disponible:", e)
        return None


def main():
    d = from_csv() or from_db()
    if not d or not any(len(v) > 1 for v in d.values()):
        print("SKIP: sin datos históricos")
        return
    for sp, v in sorted(d.items()):
        if len(v) > 1:
            print(f"{sp}: n={len(v)} sd={st.pstdev(v):.2f}")


if __name__ == "__main__":
    main()
