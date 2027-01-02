import asyncio
from contextlib import nullcontext
import datetime as dt
import math
import re
import unicodedata

from ..config import competitions as C, settings
from ..ingest.base import ProviderUnavailable, SourceError
from ..ingest.odds_api import ODDS_PRIORITY_LEAGUES
from ..logs import logj
from . import walters_core as W
from .calibration import load_params_for_sport
from .walters import SPORT_CFG

ODDS_KEYS = {"NFL": "americanfootball_nfl", "NBA": "basketball_nba", "NHL": "icehockey_nhl", "MLB": "baseball_mlb", "epl": "soccer_epl",
             "la_liga": "soccer_spain_la_liga", "serie_a": "soccer_italy_serie_a", "bundesliga": "soccer_germany_bundesliga", "ligue_1": "soccer_france_ligue_one",
             "champions_league": "soccer_uefa_champs_league", "mls": "soccer_usa_mls", "laliga2": "soccer_spain_segunda_division"}
STMAP = (("out", "Out"), ("injured reserve", "Out"), ("ir", "Out"), ("doubtful", "Doubtful"), ("questionable", "Questionable"), ("day", "Questionable"), ("probable", "Probable"))


def validate_prediction_for_storage(output):
    """Fail closed before persisting a model row that could imply an unsafe stake."""
    if not isinstance(output, dict) or not isinstance(output.get("p14"), dict):
        raise ValueError("prediction output is missing its persistence record")
    row = output["p14"]
    flags = row.get("flags")
    calibration = output.get("p9") or {}
    decision = output.get("p12") or {}
    if not isinstance(flags, dict) or not isinstance(calibration, dict) or not isinstance(decision, dict):
        raise ValueError("prediction output contains malformed guardrail metadata")

    side = row.get("side")
    if side not in ("home", "away", "none"):
        raise ValueError("prediction side is invalid")
    def finite_number(value):
        return (
            isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value))
        )

    for key in ("p_raw", "p_cal", "p_implied_novig"):
        value = row.get(key)
        if value is not None and (not finite_number(value) or not 0 <= value <= 1):
            raise ValueError(f"prediction {key} must be a finite probability in [0, 1]")
    odds = row.get("odds")
    if odds is not None and (not finite_number(odds) or odds <= 1):
        raise ValueError("prediction odds must be finite and greater than 1")
    edge = row.get("edge_pct")
    if edge is not None and not finite_number(edge):
        raise ValueError("prediction edge must be finite")

    stake = row.get("stake")
    units = output.get("units")
    max_units = decision.get("max_units", 3.0)
    if not finite_number(stake) or stake < 0:
        raise ValueError("prediction stake must be a finite non-negative number")
    if not finite_number(units) or units < 0 or abs(float(units) - float(stake)) > 1e-9:
        raise ValueError("prediction units and persisted stake do not match")
    if not finite_number(max_units) or max_units < 0 or max_units > 3.0 or stake > max_units:
        raise ValueError("prediction stake exceeds its valid maximum")

    calibrated = calibration.get("calibrated", False)
    complete = flags.get("data_completeness")
    outlier = flags.get("outlier")
    rotation_risk = flags.get("rotation_risk", False)
    if not all(isinstance(value, bool) for value in (calibrated, complete, outlier, rotation_risk)):
        raise ValueError("prediction guardrail flags must be booleans")
    if side == "none" and stake > 0:
        raise ValueError("a no-side prediction cannot carry a stake")
    if stake > 0 and (not complete or outlier or (settings.calibration_required and not calibrated)):
        raise ValueError("prediction stake violates completeness, outlier, or calibration gates")
    if stake > 0:
        from .calibration import MIN_EDGE, OUTLIER_EDGE, units_for_edge
        if edge is None or not MIN_EDGE <= edge < OUTLIER_EDGE:
            raise ValueError("prediction stake violates the live edge band")
        expected_units = units_for_edge(edge, max_units)
        if rotation_risk:
            expected_units = max(0.0, expected_units - 0.5)
        if expected_units <= 0 or abs(float(stake) - expected_units) > 1e-9:
            raise ValueError("prediction stake does not match the configured edge schedule")
    if stake > 0 and (odds is None or row.get("p_cal") is None):
        raise ValueError("a staked prediction requires real odds and calibrated probability")
    return True


def keys_ok(sport):
    from ..providers.http_clients import env
    return bool(env("ODDS_API_KEY")) and (sport != "SOC" or bool(env("APIFOOTBALL_KEY", "API_FOOTBALL_KEY")))


def nm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").lower()
    return " ".join(t for t in re.sub(r"[^a-z0-9 ]", " ", s).split() if t not in ("fc", "cf", "afc", "sc", "club"))


def same(a, b):
    a, b = nm(a), nm(b)
    # A substring match can silently bind odds to a different team (e.g. a senior side and its U21 team).
    # Without an approved provider crosswalk, only exact normalized labels are eligible; otherwise abstain.
    return bool(a and b and a == b)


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
    params = params if params is not None else load_params_for_sport(sport)
    res = []
    transaction_db = db or getattr(data, "db", None)
    for fx in data.fixtures(match_date, sport):
        try:
            # A fixture is one unit of work. If a later persistence step fails,
            # roll back only that fixture and keep earlier successful fixtures.
            transaction = transaction_db.begin_nested() if transaction_db is not None else nullcontext()
            with transaction:
                o, od = process(fx, data, params)
                o["fx"] = fx
                data.store(fx, o, od)
            res.append(o)
        except ProviderUnavailable:
            # Missing provider evidence is terminal and must not be mislabeled
            # as an ordinary malformed-fixture failure.
            raise
        except Exception as e:  # noqa: BLE001
            # Database/ORM failures are batch infrastructure failures, not bad
            # fixture data. Propagate them so the caller can roll back/stop.
            from sqlalchemy.exc import SQLAlchemyError
            if isinstance(e, SQLAlchemyError):
                raise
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
    def __init__(self, db, clients=None, source_gate=None):
        from ..providers import http_clients as H
        self.db, self._ev = db, {}
        # Direct clients share the same fail-closed source policy seam.
        # Injected test clients remain explicit test doubles.
        self.af = (clients or {}).get("af") or H.ApiFootballClient(source_gate=source_gate)
        self.od = (clients or {}).get("od") or H.TheOddsApiClient(source_gate=source_gate)
        self.om = (clients or {}).get("om") or H.OpenMeteoClient(source_gate=source_gate)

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
        from ..engine.competition_resolver import resolve_all
        from ..ingest.api_football import LEAGUE_IDS
        from .. import cache
        from .historical_backfill import _upsert_fixture

        ids = {v: k for k, v in LEAGUE_IDS.items()}
        for key, resolved in resolve_all(
            lambda provider, query: ((run(self.af.leagues(query["search"], query.get("type", "cup"))) or {}).get("data") or []),
            cache.get_json, cache.set_json,
        ).items():
            if resolved:
                ids[resolved["id"]] = key

        response = run(self.af.fixtures(day))
        for fixture in (response or {}).get("data") or []:
            try:
                league_id = fixture["league"]["id"]
                if not isinstance(league_id, int) or isinstance(league_id, bool):
                    raise ValueError("provider fixture has an invalid league ID")
                league = ids.get(league_id)
                provider_fixture = fixture["fixture"]
                status = provider_fixture["status"]["short"]
                if not league or status not in ("NS", "TBD"):
                    continue
                kickoff = dt.datetime.fromisoformat(
                    str(provider_fixture["date"]).replace("Z", "+00:00")
                )
                teams = fixture["teams"]
                home, away = teams["home"], teams["away"]
                goals = fixture.get("goals") or {}
                # A rejected fixture must not leak a first-team insert if the
                # second team conflicts. Keep each upsert inside its own SAVEPOINT.
                with self.db.begin_nested():
                    _upsert_fixture(self.db, league, {
                        "fixture_id": provider_fixture["id"],
                        "date": kickoff,
                        "status": status,
                        "home": home["name"],
                        "home_api_id": home["id"],
                        "away": away["name"],
                        "away_api_id": away["id"],
                        "home_goals": goals.get("home"),
                        "away_goals": goals.get("away"),
                    })
                # Round metadata is persisted only in the canonical fixture row.
                # The former round:{league}:{fixture_id} cache key has no readers;
                # publishing it here would escape the caller-owned outer transaction.
            except (KeyError, TypeError, ValueError) as exc:
                logj(
                    "warning", "soccer_live_fixture_rejected",
                    fixture=(fixture.get("fixture") or {}).get("id"),
                    error=str(exc),
                )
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
        """Soccer requiere >=5 observaciones emparejadas con partidos finales verificados."""
        if fx.get("sport") != "SOC":
            return True
        from .soccer_xg_data import load_verified_team_xg
        for tid in (fx["hid"], fx["aid"]):
            rows = load_verified_team_xg(self.db, tid, fx["kickoff"], lookback_days=420, limit=10)
            if len(rows) < 5:
                return False
        return True

    def weather(self, fx):
        """Weather is optional context: typed source failures degrade to missing, never zero."""
        try:
            lat, lon = fx.get("lat"), fx.get("lon")
            if lat is None and fx.get("city"):
                g = run(self.om.geocode(fx["city"]))
                lat, lon = (g["data"]["lat"], g["data"]["lon"]) if g else (None, None)
            if lat is None:
                return None
            w = run(self.om.at(lat, lon, fx["kickoff"]))
            return w["data"] if w else None
        except SourceError:
            # Explicit optional-weather policy. Unexpected bugs and persistence
            # failures are not SourceError and continue to propagate.
            return None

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
        kickoff = fx["kickoff"]
        if kickoff.tzinfo is None:
            kickoff = kickoff.replace(tzinfo=dt.timezone.utc)
        cutoff = kickoff - dt.timedelta(hours=36)
        for t, tid in (("h", fx["hid"]), ("a", fx["aid"])):
            injury_rows = self.db.scalars(select(InjuryRec).where(
                InjuryRec.team_id == tid,
                InjuryRec.fetched_at >= cutoff,
                InjuryRec.fetched_at < kickoff,
            ))
            for i in injury_rows:
                st = next((v for k, v in STMAP if k in (i.status or "").lower()), None)
                if st:
                    out.append({"t": t, "v": i.value, "bk": i.backup_value if i.backup_value is not None else 0.0, "st": st, "key": bool(i.is_qb)})
        return out

    def store(self, fx, o, od):
        from sqlalchemy import select
        from .. import pipeline as P
        from ..models import ModelPrediction, OddsSnap
        from . import calibration as cal
        validate_prediction_for_storage(o)
        r, db, now = o["p14"], self.db, dt.datetime.now(dt.timezone.utc)
        if fx["kickoff"] <= now:
            return
        mp = db.scalar(select(ModelPrediction).where(ModelPrediction.match_id == fx["id"], ModelPrediction.market == "spread")) or ModelPrediction(match_id=fx["id"], market="spread")
        selected_line = None
        if od and r["side"] == "home":
            selected_line = -od["line"]
        elif od and r["side"] == "away":
            selected_line = od["line"]
        mp.match_date, mp.sport, mp.league, mp.side, mp.line = fx["kickoff"], r["sport"], r["league"], r["side"], selected_line
        mp.engine_version = cal.production_engine_version(r["sport"])
        mp.odds, mp.p_raw, mp.p_cal, mp.p_implied_novig, mp.edge_pct, mp.stake = r["odds"], r["p_raw"], r["p_cal"], r["p_implied_novig"], r["edge_pct"], float(r["stake"] or 0)
        mp.calibrated, mp.outlier, mp.competition, mp.flags, mp.updated_at = bool(o.get("p9", {}).get("calibrated")), bool(r["flags"]["outlier"]), fx.get("comp"), r["flags"], now
        db.add(mp)
        if od:
            s = db.scalar(select(OddsSnap).where(OddsSnap.match_id == fx["id"], OddsSnap.market == "spread")) or OddsSnap(match_id=fx["id"], market="spread")
            incoming_at = od.get("fetched_at") or now
            if isinstance(incoming_at, str):
                incoming_at = dt.datetime.fromisoformat(incoming_at.replace("Z", "+00:00"))
            if incoming_at.tzinfo is None:
                incoming_at = incoming_at.replace(tzinfo=dt.timezone.utc)
            stored_at = s.fetched_at
            if isinstance(stored_at, str):
                stored_at = dt.datetime.fromisoformat(stored_at.replace("Z", "+00:00"))
            if stored_at is not None and stored_at.tzinfo is None:
                stored_at = stored_at.replace(tzinfo=dt.timezone.utc)
            # The active prediction writer also preserves snapshot ordering;
            # do not let a delayed response replace a newer persisted quote.
            if stored_at is None or incoming_at.astimezone(dt.timezone.utc) >= stored_at.astimezone(dt.timezone.utc):
                s.line, s.price_home, s.price_away, s.n_books, s.fetched_at = -od["line"], od["price_home"], od["price_away"], od["books"], incoming_at
                db.add(s)
        side, ln = o["side"], (od or {}).get("line")
        tip = "Sin apuesta" if side == "none" or ln is None else f"{fx['home'] if side == 'home' else fx['away']} {(-ln if side == 'home' else ln):+g}"
        miss = o["p1"]["missing"]
        detail = {"p_raw": r["p_raw"], "p_cal": r["p_cal"], "calibrated": bool(o.get("p9", {}).get("calibrated")), "p_implied_novig": r["p_implied_novig"], "odds": r["odds"],
                  "flags": o["p12"].get("flags", []), "data_complete": not miss, "missing": miss, "outlier": bool(r["flags"]["outlier"]), "home_advantage": o["home_advantage"],
                  "max_units": o["p12"].get("max_units", 3.0), "rotation_risk": r["flags"]["rotation_risk"], "neutral_venue": r["flags"]["neutral_venue"]}
        P._save_pred(db, fx["id"], "spread", side, o.get("p7") or 0.0, o["units"], r["edge_pct"] or 0.0, r["p_cal"] or 0.5, r["p_implied_novig"] or 0.5, tip,
                     f"Delta {o.get('p7') or 0:+.2f}; margen {o.get('p6') or 0:+.2f}", detail)