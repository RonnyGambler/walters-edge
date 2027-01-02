"""Pipeline EDA (Extraer -> Decidir -> Registrar). Cada función es independiente y tolera que su fuente falle."""
from __future__ import annotations

import datetime as dt
from statistics import NormalDist

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from . import cache
from .config import settings
from .engine import GameContext, Injury, TeamState, WaltersEngine, Weather
from .engine import poisson
from .engine import calibration as cal
from .engine.walters import SPORT_CFG
from .config import competitions as comps
from .ingest import ApiFootball, ApiSports, OddsApi, OpenMeteo, SourceError
from .ingest.odds_api import ODDS_PRIORITY_LEAGUES
from .providers import registry
from .ingest.names import resolve_team_name, us_meta, us_short
from .ingest.news import NewsApi, sentiment_points
from .ingest.scraper import scrape_headlines
from .logs import logj
from .models import (InjuryRec, Match, ModelPrediction, NewsItem, OddsSnap, Prediction, RatingRec, Team, TeamStat, WeatherSnap, now)

LEAGUE_SPORT = {"nfl": "NFL", "nba": "NBA", "mlb": "MLB", "epl": "SOC", "la_liga": "SOC", "serie_a": "SOC",
                "bundesliga": "SOC", "ligue_1": "SOC", "champions_league": "SOC"}
ENGINE = WaltersEngine(min_delta=settings.min_delta)


def _utc(d: dt.datetime) -> dt.datetime:
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


# ------------------------------------------------------------------ equipos y partidos
def team_for(db: Session, sport: str, name: str) -> Team:
    """Resolve a canonical team; never create a row when stored Soccer identity is ambiguous."""
    if sport != "SOC":
        short = us_short(sport, name) or name
        t = db.scalar(select(Team).where(Team.sport == sport, Team.short == short))
        if t:
            return t
        meta = us_meta(sport, short) or {}
        t = Team(sport=sport, name=name, short=short, lat=meta.get("lat"), lon=meta.get("lon"), tz=meta.get("tz"), roof=meta.get("roof", ""))
    else:
        names = db.scalars(select(Team.name).where(Team.sport == "SOC")).all()
        matched_name, status = resolve_team_name(name, names)
        if status == "matched":
            team = db.scalar(select(Team).where(Team.sport == "SOC", Team.name == matched_name))
            if team is None:
                raise RuntimeError(f"resolved Soccer team disappeared during lookup: {matched_name!r}")
            return team
        if status == "ambiguous":
            raise ValueError(f"ambiguous Soccer team identity; refusing to create canonical team for {name!r}")
        t = Team(sport="SOC", name=name, short=name)
    db.add(t)
    db.flush()
    return t


def find_match(db: Session, league: str, ext_id: str, home: Team, away: Team, kickoff: dt.datetime):
    sport = LEAGUE_SPORT.get(league, league.upper())
    m = db.scalar(select(Match).where(Match.league == league, Match.ext_id == ext_id))
    if m is not None:
        if m.sport != sport or m.home_id != home.id or m.away_id != away.id:
            raise ValueError(
                f"match identity conflict for {league}/{ext_id}: "
                f"stored sport/teams=({m.sport}, {m.home_id}, {m.away_id}), "
                f"incoming sport/teams=({sport}, {home.id}, {away.id})"
            )
        return m

    lo, hi = kickoff - dt.timedelta(hours=14), kickoff + dt.timedelta(hours=14)
    candidates = db.scalars(
        select(Match).where(
            Match.sport == sport,
            Match.home_id == home.id,
            Match.away_id == away.id,
            Match.kickoff.between(lo, hi),
        ).limit(2)
    ).all()
    # Cross-provider fallback is safe only when it identifies exactly one
    # canonical fixture. Abstain rather than selecting an arbitrary row.
    return candidates[0] if len(candidates) == 1 else None


def upsert_match(db: Session, league: str, ext_id: str, home_name: str, away_name: str, kickoff: dt.datetime, **kw) -> Match:
    sport = LEAGUE_SPORT.get(league, league.upper())
    # SQLite's legacy transaction mode does not necessarily begin a DBAPI
    # transaction for SELECT/Session autobegin. A SAVEPOINT created first can
    # then become the outermost transaction; releasing it would survive a later
    # Session.rollback(). Establish a real outer transaction before the fixture
    # SAVEPOINT so caller rollback semantics remain intact on SQLite too.
    if db.get_bind().dialect.name == "sqlite":
        connection = db.connection()
        driver_connection = connection.connection.driver_connection
        if not driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN")

    # Resolve and persist both participants plus the fixture as one unit. If the
    # second identity is ambiguous, a newly inserted first team must not remain
    # pending in a caller-owned transaction.
    with db.begin_nested():
        home, away = team_for(db, sport, home_name), team_for(db, sport, away_name)
        m = find_match(db, league, ext_id, home, away, _utc(kickoff))
        if not m:
            m = Match(sport=sport, league=league, ext_id=ext_id, home_id=home.id, away_id=away.id, kickoff=_utc(kickoff))
            db.add(m)
        m.kickoff = _utc(kickoff)
        for k, v in kw.items():
            setattr(m, k, v)
        db.flush()
    return m


def upsert_odds(db: Session, match_id: int, market: str, vals: dict, fetched_at: dt.datetime | None = None) -> None:
    incoming_at = _utc(fetched_at) if fetched_at else now()
    o = db.scalar(select(OddsSnap).where(OddsSnap.match_id == match_id, OddsSnap.market == market))
    if o is not None and o.fetched_at is not None and _utc(o.fetched_at) > incoming_at:
        # Delayed cache/provider responses must not roll the stored market snapshot
        # backwards to older prices after a newer observation has been persisted.
        return
    if not o:
        o = OddsSnap(match_id=match_id, market=market)
        db.add(o)
    for k, v in vals.items():
        setattr(o, k, v)
    o.fetched_at = incoming_at


# ------------------------------------------------------------------ EXTRAER
def ingest_odds(db: Session, hours: int | None = None, *, commit: bool = True) -> int:
    """Cuotas vía registro (primario -> respaldo -> caché). `hours` limita la ventana (p. ej. 2 h para 'en vivo')."""
    n = 0
    for league in ODDS_PRIORITY_LEAGUES:
        try:
            res = registry.call("odds", league=league, hours=hours or settings.window_hours)
        except SourceError as e:
            cache.mark_source(f"odds:{league}", False, str(e))
            continue
        for ev in res.data:
            ev = ev if isinstance(ev, dict) else ev.to_dict()
            if not ev["markets"]:
                continue                                # calendario sin cuotas (p. ej. respaldo sin esquema verificado)
            m = upsert_match(db, league, ev["ext_id"], ev["home"], ev["away"], ev["kickoff"])
            for market, vals in ev["markets"].items():
                odds_values = dict(vals)
                market_fetched_at = odds_values.pop("fetched_at", None)
                upsert_odds(db, m.id, market, odds_values, fetched_at=market_fetched_at or ev.get("fetched_at"))
            n += 1
        cache.mark_source(f"odds:{league}", True, f"{len(res.data)} eventos vía {res.provider}" + (f" (snapshot en caché {res.stale_seconds}s)" if res.cached else ""))
    if commit:
        db.commit()
    return n


def ingest_results(db: Session, bootstrap: bool = False, *, commit: bool = True) -> None:
    """Resultados finales: Odds API (3 días), API-Football (fútbol) y API-Sports (histórico NFL/NBA/MLB si es arranque)."""
    odds = OddsApi(source_gate=registry.source_gate)
    # Los resultados de fútbol se obtienen por API-Football; reservamos Odds API scores para NBA.
    for league in ("nba",):
        try:
            for r in odds.scores(league):
                upsert_match(db, league, r["ext_id"], r["home"], r["away"], r["kickoff"], status="final",
                             home_score=r["home_score"], away_score=r["away_score"])
            cache.mark_source(f"scores:{league}", True)
        except SourceError as e:
            cache.mark_source(f"scores:{league}", False, str(e))
    af = ApiFootball(source_gate=registry.source_gate)
    today = dt.date.today()
    for league in ("epl", "la_liga", "serie_a", "bundesliga", "ligue_1", "champions_league"):
        try:
            start = dt.date(today.year if today.month >= 7 else today.year - 1, 8, 1) if bootstrap else today - dt.timedelta(days=3)
            for fx in af.fixtures_between(league, start, today):
                if fx["status"] not in ("FT", "AET", "PEN"):
                    continue
                m = upsert_match(db, league, f"af-{fx['fixture_id']}", fx["home"], fx["away"], fx["date"], status="final",
                                 home_score=fx["home_goals"], away_score=fx["away_goals"], fixture_id=fx["fixture_id"])
                _link_api_team(db, m.home_id, fx["home_api_id"], fx["city"])
                _link_api_team(db, m.away_id, fx["away_api_id"], None)
            cache.mark_source(f"results:{league}", True)
        except SourceError as e:
            cache.mark_source(f"results:{league}", False, str(e))
    if bootstrap:
        sp = ApiSports(source_gate=registry.source_gate)
        for sport in ("NFL", "NBA", "MLB"):
            try:
                for g in sp.finished_games(sport):
                    upsert_match(db, sport.lower(), g["ext_id"], g["home"], g["away"], g["kickoff"], status="final",
                                 home_score=g["home_score"], away_score=g["away_score"])
                cache.mark_source(f"history:{sport}", True)
            except SourceError as e:
                cache.mark_source(f"history:{sport}", False, str(e))
    if commit:
        db.commit()


def _link_api_team(db: Session, team_id: int, api_id, city) -> None:
    t = db.get(Team, team_id)
    if t is None:
        return
    if api_id and not t.api_id:
        t.api_id = api_id
    if city and not t.city:
        t.city = city


def attach_fixtures(db: Session, *, commit: bool = True) -> None:
    """Fútbol: enlaza partidos próximos con su fixture de API-Football (ids de equipo, ciudad del estadio)."""
    af, today = ApiFootball(source_gate=registry.source_gate), dt.date.today()
    for league in ("epl", "la_liga", "serie_a", "bundesliga", "ligue_1", "champions_league"):
        try:
            for fx in af.fixtures_between(league, today, today + dt.timedelta(days=4)):
                home, away = team_for(db, "SOC", fx["home"]), team_for(db, "SOC", fx["away"])
                m = find_match(db, league, f"af-{fx['fixture_id']}", home, away, _utc(fx["date"]))
                if m:
                    m.fixture_id = fx["fixture_id"]
                _link_api_team(db, home.id, fx["home_api_id"], fx["city"])
                _link_api_team(db, away.id, fx["away_api_id"], None)
            cache.mark_source(f"fixtures:{league}", True)
        except SourceError as e:
            cache.mark_source(f"fixtures:{league}", False, str(e))
    if commit:
        db.commit()


def refresh_team_stats(db: Session, matches: list, *, commit: bool = True) -> None:
    """Últimos 10 partidos con xG/córners/tarjetas (fútbol). Respeta MAX_STAT_CALLS_PER_RUN."""
    af, calls = ApiFootball(source_gate=registry.source_gate), 0
    teams = {t for m in matches if m.sport == "SOC" for t in (m.home_id, m.away_id)}
    for tid in teams:
        team = db.get(Team, tid)
        if not team or not team.api_id:
            continue
        try:
            fixtures = af.last_fixtures(team.api_id, 10)
        except SourceError as e:
            cache.mark_source("api_football:last", False, str(e))
            continue
        for fx in fixtures:
            row = db.scalar(select(TeamStat).where(TeamStat.team_id == tid, TeamStat.fixture_id == fx["fixture_id"]))
            home = fx["home_api_id"] == team.api_id
            if row is None:
                row = TeamStat(team_id=tid, fixture_id=fx["fixture_id"], date=_utc(fx["date"]), venue="H" if home else "A",
                               opponent=fx["away"] if home else fx["home"],
                               gf=(fx["home_goals"] if home else fx["away_goals"]) or 0,
                               ga=(fx["away_goals"] if home else fx["home_goals"]) or 0)
                db.add(row)
            if row.xg_for is None and calls < settings.max_stat_calls_per_run:
                calls += 1
                try:
                    st = af.fixture_stats(fx["fixture_id"])
                    mine, theirs = st.get(team.api_id, {}), st.get(fx["away_api_id"] if home else fx["home_api_id"], {})
                    row.xg_for, row.xg_against = mine.get("xg"), theirs.get("xg")
                    row.corners, row.cards = mine.get("corners"), mine.get("cards")
                    row.updated_at = now()
                except SourceError:
                    break
    if commit:
        db.commit()


def refresh_weather(db: Session, matches: list, *, commit: bool = True) -> None:
    om = OpenMeteo(source_gate=registry.source_gate)      # geocodificación y huso; el pronóstico va por el registro (Open-Meteo -> OpenWeatherMap -> caché)
    for m in matches:
        if not SPORT_CFG[m.sport]["outdoor"]:
            continue
        home = db.get(Team, m.home_id)
        if home.roof == "D":
            continue
        try:
            if (home.lat is None) and home.city:
                g = om.geocode(home.city)
                if g:
                    home.lat, home.lon = g["lat"], g["lon"]
            if home.lat is not None and home.tz is None:
                home.tz = om.utc_offset_hours(home.lat, home.lon)
            if home.lat is None or (_utc(m.kickoff) - dt.datetime.now(dt.timezone.utc)).days > 7:
                continue
            weather_result = registry.call("weather", lat=round(home.lat, 3), lon=round(home.lon, 3), when=_utc(m.kickoff).replace(minute=0, second=0, microsecond=0))
            w = weather_result.data
            snap = db.get(WeatherSnap, m.id) or WeatherSnap(match_id=m.id)
            source_at = now() - dt.timedelta(seconds=weather_result.stale_seconds or 0) if weather_result.cached else now()
            snap.temp_f, snap.wind_mph, snap.precip_mm, snap.fetched_at = w["temp_f"], w["wind_mph"], w["precip_mm"], source_at
            db.merge(snap)
            if weather_result.cached:
                cache.mark_source("weather", False, f"caché de {weather_result.stale_seconds}s; proveedor no disponible")
        except SourceError as e:
            cache.mark_source("open_meteo", False, str(e))
    if commit:
        db.commit()


def refresh_injuries(db: Session, *, commit: bool = True) -> None:
    """Lesiones por deporte vía registro. `injuries_status:{deporte}` dice qué proveedor respondió (lo usa el Top 5)."""
    for sport in ("NFL", "NBA", "MLB", "SOC"):
        try:
            res = registry.call("injuries", sport=sport)
        except SourceError as e:
            cache.mark_source(f"injuries:{sport}", False, str(e))
            continue
        rows = [r for r in res.data if r.get("sport") == sport]
        source_at = now() - dt.timedelta(seconds=res.stale_seconds or 0) if res.cached else now()
        # API-Football injury rows carry provider IDs. Resolve the team only by
        # its exact sport-scoped provider ID; never fuzzy-match an injury team
        # name or create a new canonical team from an injury report.
        prepared = []
        try:
            for r in rows:
                if not isinstance(r, dict):
                    raise SourceError("injury provider returned a non-object row")
                if sport == "SOC" and res.provider == "api_football_injuries":
                    team_api_id = r.get("team_api_id")
                    player_api_id = r.get("player_api_id")
                    if type(team_api_id) is not int or team_api_id <= 0:
                        raise SourceError("API-Football injury row has invalid team_api_id")
                    if type(player_api_id) is not int or player_api_id <= 0:
                        raise SourceError("API-Football injury row has invalid player_api_id")
                    team = db.scalar(select(Team).where(Team.sport == "SOC", Team.api_id == team_api_id))
                    if team is None:
                        raise SourceError(f"API-Football injury team ID {team_api_id} has no exact SOC crosswalk")
                else:
                    team = team_for(db, sport, r["team"])
                prepared.append((team, r))
        except (KeyError, SourceError) as exc:
            # Validate every row before deleting the current snapshot. A bad or
            # unmapped provider identity must not erase the last usable report.
            cache.mark_source(f"injuries:{sport}", False, str(exc))
            continue

        team_ids = db.scalars(select(Team.id).where(Team.sport == sport)).all()
        if team_ids:
            db.execute(delete(InjuryRec).where(InjuryRec.team_id.in_(team_ids)))
        for team, r in prepared:
            db.add(InjuryRec(team_id=team.id, player=r["player"], position=r.get("position"), status=r["status"],
                             is_qb=bool(r.get("is_qb")), value=float(r.get("value") or 0), backup_value=r.get("backup_value"),
                             source=res.provider, fetched_at=source_at))
        cache.set_json(f"injuries_status:{sport}", {"provider": res.provider, "rows": len(rows), "cached": res.cached,
                                                     "at": source_at.isoformat()}, 24 * 3600)
        cache.mark_source(f"injuries:{sport}", not res.cached,
                          f"{len(rows)} registros vía {res.provider}" + (f" (caché {res.stale_seconds}s; proveedor no disponible)" if res.cached else ""))
    if commit:
        db.commit()


def refresh_news(db: Session, matches: list, max_teams: int = 20, *, commit: bool = True) -> None:
    teams = list({t for m in matches for t in (m.home_id, m.away_id)})[:max_teams]
    for tid in teams:
        team = db.get(Team, tid)
        items: list = []
        try:
            items += registry.call("news", team=team.name).data
        except SourceError:
            pass                                       # sin noticias -> ajuste 0 (degradación pedida)
        items += scrape_headlines(team.name, source_gate=registry.source_gate)
        if items:
            db.execute(delete(NewsItem).where(NewsItem.team_id == tid))
            for it in items[:20]:
                db.add(NewsItem(team_id=tid, title=it["title"][:300], url=it.get("url"), source=it["source"][:40]))
        cache.set_json(f"news_pts:{tid}", sentiment_points([i["title"] for i in items]), 4 * 3600)   # 0 si no hubo noticias
    if commit:
        db.commit()


def publish_rating_hfa(hfa_by_sport: dict[str, float]) -> None:
    """Publish computed HFA values only after their owning DB transaction commits."""
    for sport, hfa in hfa_by_sport.items():
        cache.set_json(f"hfa:{sport}", hfa, 14 * 86400)


def recompute_ratings(db: Session, *, commit: bool = True) -> dict[str, float]:
    """Recompute ratings; caller-owned transactions defer HFA cache publication."""
    since = now() - dt.timedelta(days=420)
    hfa_by_sport: dict[str, float] = {}
    for sport in SPORT_CFG:
        rows = db.execute(select(Match).where(Match.sport == sport, Match.status == "final", Match.kickoff >= since,
                                              Match.home_score.is_not(None), Match.away_score.is_not(None))).scalars().all()
        t_now = now()
        games = [(m.home_id, m.away_id, m.home_score - m.away_score, m.neutral, _utc(m.kickoff)) for m in rows]
        ratings, hfa = ENGINE.power_ratings(games, sport, as_of=t_now)      # solo partidos anteriores a "ahora": sin fuga de datos
        index = ENGINE.rating_index(ratings)
        for tid, r in ratings.items():
            rec = db.get(RatingRec, tid) or RatingRec(team_id=tid, sport=sport, rating=r, index=index[tid])
            rec.rating, rec.index, rec.as_of = r, index[tid], now()
            db.merge(rec)
        hfa_by_sport[sport] = hfa
        logj("info", "ratings_recomputed", sport=sport, teams=len(ratings), games=len(games), hfa=hfa)
    if commit:
        db.commit()
        publish_rating_hfa(hfa_by_sport)
    return hfa_by_sport


# ------------------------------------------------------------------ DECIDIR
def previous_match(db: Session, team_id: int, before: dt.datetime):
    return db.scalar(select(Match).where(or_(Match.home_id == team_id, Match.away_id == team_id), Match.status == "final",
                                         Match.kickoff < before).order_by(Match.kickoff.desc()).limit(1))


def team_state(db: Session, team: Team, match: Match, is_home: bool) -> TeamState:
    rec = db.get(RatingRec, team.id)
    st = TeamState(name=team.short, rating=rec.rating if rec else None, home_is_dome=(team.roof == "D"))
    prev = previous_match(db, team.id, _utc(match.kickoff))
    if prev and prev.home_score is not None:
        st.rest_days = (_utc(match.kickoff) - _utc(prev.kickoff)).days
        was_home = prev.home_id == team.id
        st.last_margin = (prev.home_score - prev.away_score) * (1 if was_home else -1)
        ph = db.get(Team, prev.home_id)
        local = _utc(prev.kickoff) + dt.timedelta(hours=ph.tz or 0)
        st.prev_was_mnf = local.weekday() == 0 and local.hour >= 19
    injury_cutoff = _utc(match.kickoff)
    injury_since = injury_cutoff - dt.timedelta(hours=36)
    # Only use injury snapshots already available before kickoff and still fresh.
    # The current InjuryRec table is a replaceable snapshot, not historical storage.
    injury_stmt = select(InjuryRec).where(
        InjuryRec.team_id == team.id,
        InjuryRec.fetched_at >= injury_since,
        InjuryRec.fetched_at < injury_cutoff,
    )
    for inj in db.scalars(injury_stmt).all():
        st.injuries.append(Injury(inj.player, inj.status, inj.is_qb, inj.value, inj.backup_value))
        if inj.is_qb and inj.value >= 9.0:
            st.qb_tier = "elite"
    st.news_points = cache.get_json(f"news_pts:{team.id}") or 0.0
    return st


def house_margin(sport: str, odds: dict):
    """Margen esperado del local según la casa. Devuelve (margen, estimado?)."""
    sp = odds.get("spread")
    if sp and sp.line is not None:
        return -sp.line, False
    h = odds.get("h2h")
    if h and h.price_home and h.price_away:
        probs = ENGINE.no_vig([h.price_home, h.price_away] + ([h.price_draw] if h.price_draw else []))
        p = probs[0] + (probs[2] / 2 if len(probs) > 2 else 0)
        p = min(.995, max(.005, p))
        return SPORT_CFG[sport]["sd"] * NormalDist().inv_cdf(p), True
    return None, False


def _tip_line(x: float) -> str:
    return f"{x:+g}"


def predict(db: Session, m: Match) -> None:
    home, away = db.get(Team, m.home_id), db.get(Team, m.away_id)
    odds = {o.market: o for o in db.scalars(select(OddsSnap).where(OddsSnap.match_id == m.id)).all()}
    margin_house, estimated = house_margin(m.sport, odds)
    if margin_house is None:
        return
    w = db.get(WeatherSnap, m.id)
    ctx = GameContext(
        sport=m.sport, home=team_state(db, home, m, True), away=team_state(db, away, m, False),
        line_home_margin=margin_house, stadium_closed=(home.roof == "D"), neutral=m.neutral,
        weather=Weather(w.temp_f, w.wind_mph, w.precip_mm) if w else None,
        away_tz_shift_east=((home.tz - away.tz) if (home.tz is not None and away.tz is not None) else 0.0),
        competition=(m.league if comps.is_cup(m.league) else None), line_is_estimated=estimated,
        missing=_critical_missing(db, m, home, away, w))
    sp = odds.get("spread")
    h2 = odds.get("h2h")
    pr_h, pr_a = (sp.price_home, sp.price_away) if sp else ((h2.price_home, h2.price_away) if h2 else (None, None))
    dec = ENGINE.evaluate(ctx, pr_h, pr_a, params=cal.load_params(), require_calibrated=settings.calibration_required)
    detail = {
        "margin_pred": dec.margin_pred, "house_margin": round(margin_house, 2), "estimated_line": estimated,
        "ratings": {"home": ctx.home.rating, "away": ctx.away.rating},
        "adjustments": [{"team": a.team, "key": a.key, "points": round(a.points, 2), "note": a.note} for a in dec.adjustments],
        "weather": ({"temp_f": w.temp_f, "wind_mph": w.wind_mph, "precip_mm": w.precip_mm} if w else None),
        "p_raw": dec.p_raw, "p_cal": dec.p_cal, "calibrated": dec.calibrated, "p_implied_novig": dec.p_implied_novig,
        "flags": dec.flags, "data_complete": dec.data_complete, "outlier": dec.outlier, "home_advantage": dec.home_advantage,
        "max_units": dec.max_units, "missing": ctx.missing,
        "odds": ((sp.price_home if dec.side == "home" else sp.price_away) if sp else ((h2.price_home if dec.side == "home" else h2.price_away) if h2 else None)),
        "tz_shift_east": ctx.away_tz_shift_east, "rest_days": {"home": ctx.home.rest_days, "away": ctx.away.rest_days},
    }
    if dec.side == "none":
        _save_pred(db, m.id, "spread" if sp else "h2h", "none", dec.delta_home, 0, None, dec.prob_model, dec.prob_market, "Sin apuesta", dec.reasoning, detail, m=m)
    elif sp:
        line = (sp.best_home if dec.side == "home" else -sp.best_away) if (sp.best_home is not None and sp.best_away is not None) else (sp.line if dec.side == "home" else -sp.line)
        team = home if dec.side == "home" else away
        _save_pred(db, m.id, "spread", dec.side, dec.delta_side, dec.units, dec.edge_pct, dec.prob_model, dec.prob_market,
                   f"{team.short} {_tip_line(line)}", dec.reasoning, detail, m=m, line=line)
    else:                                              # sin spread: se recomienda moneyline / 1X2 con la ventaja del modelo
        h = odds["h2h"]
        team = home if dec.side == "home" else away
        edge = dec.edge_pct          # el edge ya sale de p_cal − p_implícita sin margen (evaluate); no se recalcula con la prob. sin calibrar
        _save_pred(db, m.id, "h2h", dec.side, dec.delta_side, dec.units, edge, dec.prob_model, dec.prob_market,
                   f"Gana {team.short}", dec.reasoning, detail, m=m)
    if m.sport == "SOC":
        _predict_totals(db, m, odds)


def _predict_totals(db: Session, m: Match, odds: dict) -> None:
    t = odds.get("totals")
    if not t or not t.price_home or not t.price_away:
        return
    stats = {}
    for tid in (m.home_id, m.away_id):
        rows = db.scalars(select(TeamStat).where(TeamStat.team_id == tid, TeamStat.xg_for.is_not(None)).order_by(TeamStat.date.desc()).limit(10)).all()
        if len(rows) < 5:
            return                                      # sin xG suficiente no se inventa un mercado
        stats[tid] = (sum(r.xg_for for r in rows) / len(rows), sum(r.xg_against for r in rows) / len(rows))
    lh, la = poisson.expected_goals(stats[m.home_id][0], stats[m.home_id][1], stats[m.away_id][0], stats[m.away_id][1])
    p_over = poisson.over_prob(lh, la, t.line)
    nv = ENGINE.no_vig([t.price_home, t.price_away])
    e_over, e_under = (p_over - nv[0]) * 100, ((1 - p_over) - nv[1]) * 100
    side, edge = ("over", e_over) if e_over >= e_under else ("under", e_under)
    p_t_raw = p_over
    p_t_cal, t_cal = cal.apply_platt(p_t_raw, cal.load_params())
    # el edge se mide con la probabilidad CALIBRADA; sin Platt activo no se apuesta
    e_over, e_under = (p_t_cal - nv[0]) * 100, ((1 - p_t_cal) - nv[1]) * 100
    side, edge = ("over", e_over) if e_over >= e_under else ("under", e_under)
    lh_xg_ok = True
    units = cal.stake_decision(edge, data_complete=lh_xg_ok, calibrated=t_cal, require_calibrated=settings.calibration_required)["units"]
    label = "Más" if side == "over" else "Menos"
    _save_pred(db, m.id, "totals", side if units else "none", edge / 3, units, edge, p_t_cal if side == "over" else 1 - p_t_cal,
               nv[0] if side == "over" else nv[1], f"{label} de {t.line:g} goles" if units else "Sin apuesta",
               f"xG esperado {lh:.2f}-{la:.2f} (suma {lh + la:.2f}) frente a la línea {t.line:g}. Ventaja {edge:+.1f} %.",
               {"lambda_home": round(lh, 2), "lambda_away": round(la, 2), "line": t.line,
                "p_raw": round(p_t_raw if side == "over" else 1 - p_t_raw, 4), "p_cal": round(p_t_cal if side == "over" else 1 - p_t_cal, 4),
                "calibrated": t_cal, "p_implied_novig": round(nv[0] if side == "over" else nv[1], 4), "flags": [], "outlier": edge >= cal.OUTLIER_EDGE,
                "odds": (t.price_home if side == "over" else t.price_away)}, m=m, line=t.line)


def _save_pred(db, match_id, market, side, delta, units, edge, p_mod, p_mkt, tip, reasoning, detail, m=None, line=None) -> None:
    # The legacy writer is called with m; the versioned WaltersCore writer
    # calls this helper without m. Do not let the legacy path replace either
    # the audit row or the UI Prediction owned by the versioned pipeline.
    if m is not None:
        owned = db.scalar(select(ModelPrediction).where(
            ModelPrediction.match_id == match_id, ModelPrediction.market == market
        ))
        if owned is not None and owned.engine_version is not None:
            return
    p = db.scalar(select(Prediction).where(Prediction.match_id == match_id, Prediction.market == market)) or Prediction(match_id=match_id, market=market)
    p.side, p.delta, p.units, p.edge_pct, p.prob_model, p.prob_market = side, round(delta, 2), units, edge, p_mod, p_mkt
    p.tip, p.reasoning, p.detail, p.updated_at = tip, reasoning[:600], detail, now()
    db.add(p)
    if m is not None:
        _log_model_pred(db, m, market, side, units, edge, detail, line)
    hist = cache.get_json(f"dh:{match_id}:{market}") or []
    cache.set_json(f"dh:{match_id}:{market}", (hist + [round(delta, 2)])[-3:], 4 * 86400)   # estabilidad del delta (Top 5)


def _log_model_pred(db: Session, m: Match, market: str, side: str, units: float, edge, detail: dict, line) -> None:
    """Registra la predicción (una fila por partido+mercado, actualizada hasta que empieza el partido)."""
    if _utc(m.kickoff) <= dt.datetime.now(dt.timezone.utc):
        return                                         # el registro se congela al inicio: no se reescribe con datos posteriores
    r = db.scalar(select(ModelPrediction).where(ModelPrediction.match_id == m.id, ModelPrediction.market == market))
    # The legacy WaltersEngine path must never overwrite a row owned by the
    # versioned WaltersCore pipeline. Both paths share the unique
    # (match_id, market) key, so an engine-owned row is immutable here.
    if r is not None and r.engine_version is not None:
        return
    if r is None:
        r = ModelPrediction(match_id=m.id, market=market, match_date=_utc(m.kickoff))
    # Legacy predictions have no versioned provenance and must remain excluded
    # from sport-specific calibration candidate datasets.
    r.engine_version = None
    r.sport, r.league = m.sport, m.league
    r.side, r.line, r.odds = side, line, detail.get("odds")
    r.p_raw, r.p_cal, r.calibrated, r.p_implied_novig = detail.get("p_raw"), detail.get("p_cal"), bool(detail.get("calibrated")), detail.get("p_implied_novig")
    r.edge_pct, r.stake, r.outlier = edge, float(units or 0), bool(detail.get("outlier"))
    r.competition = m.league if comps.is_cup(m.league) else None
    r.flags, r.updated_at = detail.get("flags") or [], now()
    db.add(r)


def settle_predictions(db: Session, *, commit: bool = True) -> int:
    """Rellena `result` (win/loss/push) de las predicciones cuyo partido ya terminó. Alimenta el script de calibración."""
    n = 0
    rows = db.scalars(select(ModelPrediction).where(ModelPrediction.result.is_(None), ModelPrediction.side != "none")).all()
    for r in rows:
        m = db.get(Match, r.match_id)
        if not m or m.status != "final" or m.home_score is None or m.away_score is None:
            continue
        hs, as_ = m.home_score, m.away_score
        if r.market == "totals" and r.line is not None:
            tot = hs + as_
            res = "push" if tot == r.line else ("win" if (tot > r.line) == (r.side == "over") else "loss")
        elif r.market == "spread" and r.line is not None:
            mg = (hs - as_) if r.side == "home" else (as_ - hs)
            # ModelPrediction.line is normalized to the selected team's side
            # in both legacy and versioned writers.
            res = "push" if mg + r.line == 0 else ("win" if mg + r.line > 0 else "loss")
        elif r.market == "h2h":
            res = "win" if ((hs > as_) if r.side == "home" else (as_ > hs)) else "loss"
        else:
            continue
        r.result = res
        n += 1
    if commit:
        db.commit()
    return n


def _critical_missing(db: Session, m: Match, home: Team, away: Team, w) -> list:
    """Datos críticos ausentes (clima al aire libre, xG en fútbol). Si falta uno: data_completeness=False => fuera de Top5/Combo."""
    miss = []
    if SPORT_CFG[m.sport]["outdoor"] and home.roof != "D" and not w:
        miss.append("clima")
    if m.sport == "SOC":
        for t in (home, away):
            n = len(db.scalars(select(TeamStat.id).where(TeamStat.team_id == t.id, TeamStat.xg_for.is_not(None)).limit(5)).all())
            if n < 5:
                miss.append("xG")
                break
    return miss


def upcoming_matches(db: Session, hours: int | None = None) -> list:
    t0 = dt.datetime.now(dt.timezone.utc)
    return db.scalars(select(Match).where(Match.status != "final", Match.kickoff >= t0 - dt.timedelta(hours=3),
                                          Match.kickoff <= t0 + dt.timedelta(hours=hours or settings.window_hours))
                      .order_by(Match.kickoff)).all()


def predict_all(db: Session) -> int:
    ms = upcoming_matches(db)
    for m in ms:
        try:
            predict(db, m)
        except Exception as e:  # noqa: BLE001  (un partido roto no detiene el ciclo)
            logj("error", "predict_failed", match=m.id, error=str(e))
    db.commit()
    return len(ms)


def run_cycle(db: Session) -> dict:
    """Ciclo completo de 30 min: cuotas -> fixtures -> clima -> decisión."""
    n = ingest_odds(db)
    attach_fixtures(db)
    ms = upcoming_matches(db)
    refresh_weather(db, ms)
    refresh_team_stats(db, ms)
    total = predict_all(db)
    cache.set_json("last_cycle", {"at": now().isoformat(), "events": n, "matches": total}, 86400)
    return {"events": n, "matches": total}
