import asyncio
import datetime as dt
import re
import unicodedata

from ..config import competitions as C, settings
from ..ingest.odds_api import ODDS_PRIORITY_LEAGUES
from ..logs import logj
from . import walters_core as W
from .calibration import load_params
from .walters import SPORT_CFG

ODDS_KEYS = {"NFL": "americanfootball_nfl", "NBA": "basketball_nba", "NHL": "icehockey_nhl", "MLB": "baseball_mlb", "epl": "soccer_epl",
             "la_liga": "soccer_spain_la_liga", "serie_a": "soccer_italy_serie_a", "bundesliga": "soccer_germany_bundesliga", "ligue_1": "soccer_france_ligue_one",
             "champions_league": "soccer_uefa_champs_league", "mls": "soccer_usa_mls", "laliga2": "soccer_spain_segunda_division"}
STMAP = (("out", "Out"), ("injured reserve", "Out"), ("ir", "Out"), ("doubtful", "Doubtful"), ("questionable", "Questionable"), ("day", "Questionable"), ("probable", "Probable"))


def keys_ok(sport):
    from ..providers.http_clients import env
    return bool(env("ODDS_API_KEY")) and (sport != "SOC" or bool(env("APIFOOTBALL_KEY", "API_FOOTBALL_KEY")))


def nm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").lower()
    return " ".join(t for t in re.sub(r"[^a-z0-9 ]", " ", s).split() if t not in ("fc", "cf", "afc", "sc", "club"))


def same(a, b):
    a, b = nm(a), nm(b)
    return bool(a and b and (a == b or a in b or b in a))


def run(c):
    return asyncio.run(c)


def process(fx, d, params):
    sp = fx["sport"]
    od = d.odds(fx)
    if od:
        fetched = od.get("fetched_at")
        try:
            if isinstance(fetched, str):
                fetched = dt.datetime.fromisoformat(fetched.replace("Z", "+00:00"))
            if fetched is None:
                od = None
            else:
                if fetched.tzinfo is None:
                    fetched = fetched.replace(tzinfo=dt.timezone.utc)
                age = (dt.datetime.now(dt.timezone.utc) - fetched).total_seconds()
                if age < 0 or age > settings.odds_stale_minutes * 60:
                    od = None
        except (TypeError, ValueError):
            od = None
    out = sp != "SOC" and SPORT_CFG[sp]["outdoor"] or sp == "SOC"
    outdoor = bool(out and fx.get("roof") != "D")
    wx = d.weather(fx) if outdoor else None
    m = dict(id=fx["id"], date=fx["kickoff"], sport=sp, lg=fx["lg"], comp=fx.get("comp"), rd=fx.get("rd"), neutral=fx.get("neutral", False), po=fx.get("po", False),
             line=od["line"] if od else None, line_est=False, qb_ok=d.qb_ok(sp, fx["id"]), xg_ok=d.xg_ok(fx) if sp == "SOC" else True, xg_critical=sp == "SOC",
             outdoor=outdoor, roof=fx.get("roof"), alt_m=fx.get("alt_m"),
             temp_f=wx["temp_f"] if wx else None, temp_c=wx["temp_c"] if wx else None, **d.rest(fx))
    odds = {"home": od["price_home"], "away": od["price_away"]} if od else None
    return W.evaluate(m, "spread", odds, d.rating(fx["hid"], fx), d.rating(fx["aid"], fx), d.players(fx), params), od


def run_pipeline(match_date, sport, db=None, data=None, params=None):
    if data is None:
        if db is None or not keys_ok(sport):
            return []
        data = Data(db)
    params = params if params is not None else load_params()
    res = []
    for fx in data.fixtures(match_date, sport):
        try:
            o, od = process(fx, data, params)
            o["fx"] = fx
            data.store(fx, o, od)
            res.append(o)
        except Exception as e:  # noqa: BLE001
            logj("error", "pipeline_fixture_failed", fixture=fx.get("id"), error=str(e))
    return res


def run_all(db, days=(0, 1)):
    n = 0
    for k in days:
        day = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=k)).strftime("%Y-%m-%d")
        for sp in W.ORDER:
            n += len(run_pipeline(day, sp, db=db))
            db.commit()
    return n


class Data:
    def __init__(self, db, clients=None):
        from ..providers import http_clients as H
        self.db, self._ev = db, {}
        self.af, self.od, self.om = (clients or {}).get("af") or H.ApiFootballClient(), (clients or {}).get("od") or H.TheOddsApiClient(), (clients or {}).get("om") or H.OpenMeteoClient()

    def fixtures(self, day, sport):
        from sqlalchemy import select
        from ..models import Match, Team
        if sport == "SOC":
            self._soc_sync(day)
        d0 = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc)
        d1 = d0 + dt.timedelta(days=1)
        out = []
        for m in self.db.scalars(select(Match).where(Match.sport == sport, Match.status != "final", Match.kickoff >= d0, Match.kickoff < d1).order_by(Match.kickoff)):
            h, a = self.db.get(Team, m.home_id), self.db.get(Team, m.away_id)
            k = m.kickoff if m.kickoff.tzinfo else m.kickoff.replace(tzinfo=dt.timezone.utc)
            out.append(dict(id=m.id, sport=sport, lg=m.league, comp=m.league if C.is_cup(m.league) else None, rd=getattr(m, "round", None), neutral=m.neutral, kickoff=k,
                            home=h.name, away=a.name, hid=h.id, aid=a.id, lat=h.lat, lon=h.lon, city=h.city, roof=h.roof, tz_h=h.tz, tz_a=a.tz))
        return out

    def _soc_sync(self, day):
        from sqlalchemy import select
        from ..engine.competition_resolver import resolve_all
        from ..ingest.api_football import LEAGUE_IDS, season_for
        from ..models import Match, Team
        from .. import cache
        ids = {v: k for k, v in LEAGUE_IDS.items()}
        for k, r in resolve_all(lambda p, q: ((run(self.af.leagues(q["search"], q.get("type", "cup"))) or {}).get("data") or []), cache.get_json, cache.set_json).items():
            if r:
                ids[r["id"]] = k
        r = run(self.af.fixtures(day))
        for f in (r or {}).get("data") or []:
            key = ids.get(f["league"]["id"])
            if not key or f["fixture"]["status"]["short"] not in ("NS", "TBD"):
                continue
            h = self.db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == f["teams"]["home"]["id"]))
            a = self.db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == f["teams"]["away"]["id"]))
            if not (h and a) or self.db.scalar(select(Match.id).where(Match.league == key, Match.ext_id == str(f["fixture"]["id"]))):
                continue
            self.db.add(Match(sport="SOC", league=key, ext_id=str(f["fixture"]["id"]), home_id=h.id, away_id=a.id, kickoff=dt.datetime.fromisoformat(f["fixture"]["date"]),
                              fixture_id=f["fixture"]["id"]))
            cache.set_json(f"round:{key}:{f['fixture']['id']}", f["league"].get("round"), 7 * 86400)
        self.db.flush()

    def _events(self, fx):
        key = ODDS_KEYS.get(fx["lg"]) or ODDS_KEYS.get(fx["sport"])
        if not key and fx.get("comp"):
            c = C.get(fx["comp"])
            for s in ((run(self.od.sports()) or {}).get("data") or []):
                if nm(c["name"]) in nm(s.get("title", "")):
                    key = s["key"]
                    break
        if not key:
            return []
        league = fx.get("lg")
        if league not in ODDS_PRIORITY_LEAGUES:
            return []
        if key not in self._ev:
            from ..providers import registry
            result = registry.call("odds", league=league, hours=settings.window_hours)
            events = []
            for raw in result.data or []:
                ev = raw.to_dict() if hasattr(raw, "to_dict") else raw
                market = (ev.get("markets") or {}).get("spread")
                if not market:
                    continue
                events.append({
                    "home": ev["home"], "away": ev["away"],
                    # El normalizador común expresa la línea del local como -3.5;
                    # WaltersCore espera margen de mercado +3.5 cuando el local es favorito.
                    "line": -float(market["line"]),
                    "price_home": market["price_home"], "price_away": market["price_away"],
                    "books": market.get("n_books", 0),
                    "fetched_at": market.get("fetched_at") or ev.get("fetched_at"),
                })
            self._ev[key] = events
        return self._ev[key]

    def odds(self, fx):
        for e in self._events(fx):
            if same(e["home"], fx["home"]) and same(e["away"], fx["away"]):
                return e
        return None

    def rating(self, tid, fx=None):
        """No usar ratings de otro deporte, desactualizados o con menos de 5 juegos previos."""
        from sqlalchemy import or_, select
        from ..models import Match, RatingRec
        r = self.db.get(RatingRec, tid)
        if not r or not fx or r.sport != fx.get("sport") or not r.as_of:
            return None
        kickoff = fx["kickoff"]
        as_of = r.as_of
        if kickoff.tzinfo is None:
            kickoff = kickoff.replace(tzinfo=dt.timezone.utc)
        if as_of.tzinfo is None:
            as_of = as_of.replace(tzinfo=dt.timezone.utc)
        age = kickoff - as_of
        if age <= dt.timedelta(0) or age > dt.timedelta(days=7):
            return None
        recent = self.db.scalars(
            select(Match.id).where(
                Match.sport == fx["sport"],
                or_(Match.home_id == tid, Match.away_id == tid),
                Match.status == "final",
                Match.kickoff >= kickoff - dt.timedelta(days=420),
                Match.kickoff < kickoff,
                Match.home_score.is_not(None),
                Match.away_score.is_not(None),
            ).limit(5)
        ).all()
        return r.rating if len(recent) >= 5 else None

    def xg_ok(self, fx):
        """Soccer solo es completo si ambos equipos tienen >=5 partidos previos con xG válido."""
        if fx.get("sport") != "SOC":
            return True
        from sqlalchemy import select
        from ..models import TeamStat
        for tid in (fx["hid"], fx["aid"]):
            rows = self.db.scalars(
                select(TeamStat).where(
                    TeamStat.team_id == tid,
                    TeamStat.date >= fx["kickoff"] - dt.timedelta(days=420),
                    TeamStat.date < fx["kickoff"],
                    TeamStat.xg_for.is_not(None),
                    TeamStat.xg_against.is_not(None),
                ).order_by(TeamStat.date.desc()).limit(10)
            ).all()
            if len(rows) < 5:
                return False
        return True

    def weather(self, fx):
        lat, lon = fx.get("lat"), fx.get("lon")
        if lat is None and fx.get("city"):
            g = run(self.om.geocode(fx["city"]))
            lat, lon = (g["data"]["lat"], g["data"]["lon"]) if g else (None, None)
        if lat is None:
            return None
        w = run(self.om.at(lat, lon, fx["kickoff"]))
        return w["data"] if w else None

    def rest(self, fx):
        from ..pipeline import previous_match
        o = {"tz_shift": (fx["tz_h"] - fx["tz_a"]) if fx.get("tz_h") is not None and fx.get("tz_a") is not None else 0}
        for k, tid in (("h", fx["hid"]), ("a", fx["aid"])):
            p = previous_match(self.db, tid, fx["kickoff"])
            if p and p.home_score is not None:
                pk = p.kickoff if p.kickoff.tzinfo else p.kickoff.replace(tzinfo=dt.timezone.utc)
                mg = (p.home_score - p.away_score) * (1 if p.home_id == tid else -1)
                o["rest_" + k], o["loss_" + k] = (fx["kickoff"] - pk).days, max(0, -mg)
        return o

    def qb_ok(self, sport, match_id):
        """NFL/NHL picks require a fresh, explicitly confirmed starter for both teams."""
        if sport not in ("NFL", "NHL"):
            return True
        from .. import cache
        status = cache.get_json(f"lineups:match:{match_id}")
        if not isinstance(status, dict) or status.get("confirmed") is not True:
            return False
        starter_key = "home_qb" if sport == "NFL" else "home_goalie"
        away_key = "away_qb" if sport == "NFL" else "away_goalie"
        if not status.get(starter_key) or not status.get(away_key) or not status.get("source"):
            return False
        try:
            fetched_at = dt.datetime.fromisoformat(str(status["fetched_at"]).replace("Z", "+00:00"))
            if fetched_at.tzinfo is None:
                fetched_at = fetched_at.replace(tzinfo=dt.timezone.utc)
        except (KeyError, TypeError, ValueError):
            return False
        age = (dt.datetime.now(dt.timezone.utc) - fetched_at).total_seconds()
        return 0 <= age <= 12 * 3600

    def players(self, fx):
        from sqlalchemy import select
        from ..models import InjuryRec
        out = []
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=36)
        for t, tid in (("h", fx["hid"]), ("a", fx["aid"])):
            for i in self.db.scalars(select(InjuryRec).where(InjuryRec.team_id == tid, InjuryRec.fetched_at > cutoff)):
                st = next((v for k, v in STMAP if k in (i.status or "").lower()), None)
                if st:
                    out.append({"t": t, "v": i.value, "bk": i.backup_value if i.backup_value is not None else 0.0, "st": st, "key": bool(i.is_qb)})
        return out

    def store(self, fx, o, od):
        from sqlalchemy import select
        from .. import pipeline as P
        from ..models import ModelPrediction, OddsSnap
        from . import calibration as cal
        r, db, now = o["p14"], self.db, dt.datetime.now(dt.timezone.utc)
        if fx["kickoff"] <= now:
            return
        mp = db.scalar(select(ModelPrediction).where(ModelPrediction.match_id == fx["id"], ModelPrediction.market == "spread")) or ModelPrediction(match_id=fx["id"], market="spread")
        mp.match_date, mp.sport, mp.league, mp.side, mp.line = fx["kickoff"], r["sport"], r["league"], r["side"], od["line"] if od else None
        mp.engine_version = cal.PRODUCTION_ENGINE_VERSION
        mp.odds, mp.p_raw, mp.p_cal, mp.p_implied_novig, mp.edge_pct, mp.stake = r["odds"], r["p_raw"], r["p_cal"], r["p_implied_novig"], r["edge_pct"], float(r["stake"] or 0)
        mp.calibrated, mp.outlier, mp.competition, mp.flags, mp.updated_at = bool(o.get("p9", {}).get("calibrated")), bool(r["flags"]["outlier"]), fx.get("comp"), r["flags"], now
        db.add(mp)
        if od:
            s = db.scalar(select(OddsSnap).where(OddsSnap.match_id == fx["id"], OddsSnap.market == "spread")) or OddsSnap(match_id=fx["id"], market="spread")
            s.line, s.price_home, s.price_away, s.n_books, s.fetched_at = -od["line"], od["price_home"], od["price_away"], od["books"], od.get("fetched_at") or now
            db.add(s)
        side, ln = o["side"], (od or {}).get("line")
        tip = "Sin apuesta" if side == "none" or ln is None else f"{fx['home'] if side == 'home' else fx['away']} {(-ln if side == 'home' else ln):+g}"
        miss = o["p1"]["missing"]
        detail = {"p_raw": r["p_raw"], "p_cal": r["p_cal"], "calibrated": bool(o.get("p9", {}).get("calibrated")), "p_implied_novig": r["p_implied_novig"], "odds": r["odds"],
                  "flags": o["p12"].get("flags", []), "data_complete": not miss, "missing": miss, "outlier": bool(r["flags"]["outlier"]), "home_advantage": o["home_advantage"],
                  "max_units": o["p12"].get("max_units", 3.0), "rotation_risk": r["flags"]["rotation_risk"], "neutral_venue": r["flags"]["neutral_venue"]}
        P._save_pred(db, fx["id"], "spread", side, o.get("p7") or 0.0, o["units"], r["edge_pct"] or 0.0, r["p_cal"] or 0.5, r["p_implied_novig"] or 0.5, tip,
                     f"Delta {o.get('p7') or 0:+.2f}; margen {o.get('p6') or 0:+.2f}", detail)
