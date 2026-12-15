#!/usr/bin/env python3
"""Walters Edge - actualizador de datos. Solo biblioteca estándar (sin pip).

Cada ejecución:
  1. Descarga calendario, cuotas, lesionados y resultados de ESPN (API pública no documentada).
  2. Calcula power ratings (mínimos cuadrados con regularización) a partir de los resultados de la temporada.
  3. Pronóstico del clima por estadio con Open-Meteo (gratis, sin clave).
  4. (Opcional) mejores líneas de varias casas con The Odds API si existe ODDS_API_KEY.
  5. Escribe docs/data/slate.json, que lee la página.
"""
import json, os, sys, time, datetime as dt, urllib.request, urllib.parse
from statistics import NormalDist, median

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
TZ = int(os.environ.get('TZ_OFFSET', '-5'))          # La Habana en invierno
DAYS_AHEAD = int(os.environ.get('DAYS_AHEAD', '6'))
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
      'Accept': 'application/json,text/plain,*/*'}
DEBUG = []   # diagnóstico: se guarda en docs/data/debug.json
ERRS = {}

LEAGUES = [  # clave, deporte, ruta ESPN, ¿clima?
    ('nfl', 'NFL', 'football/nfl', True),
    ('nba', 'NBA', 'basketball/nba', False),
    ('mlb', 'MLB', 'baseball/mlb', True),
    ('epl', 'SOC', 'soccer/eng.1', True),
    ('la_liga', 'SOC', 'soccer/esp.1', True),
    ('serie_a', 'SOC', 'soccer/ita.1', True),
    ('bundesliga', 'SOC', 'soccer/ger.1', True),
    ('ligue_1', 'SOC', 'soccer/fra.1', True),
    ('champions_league', 'SOC', 'soccer/uefa.champions', True),
    ('laliga2', 'SOC', 'soccer/esp.2', True),          # LaLiga Hypermotion
    ('mls', 'SOC', 'soccer/usa.1', True),               # Major League Soccer
    ('nhl', 'NHL', 'hockey/nhl', False),                # pabellones cerrados: sin clima
    # --- copas y supercopas de fútbol (rutas ESPN; si una ruta no existe o no responde, esa competición se ignora sin romper nada)
    ('fa_cup', 'SOC', 'soccer/eng.fa', True),
    ('efl_cup', 'SOC', 'soccer/eng.league_cup', True),
    ('community_shield', 'SOC', 'soccer/eng.charity', True),
    ('copa_del_rey', 'SOC', 'soccer/esp.copa_del_rey', True),   # también es la copa de LaLiga Hypermotion
    ('supercopa_espana', 'SOC', 'soccer/esp.super_cup', True),
    ('uefa_super_cup', 'SOC', 'soccer/uefa.super_cup', True),
    ('us_open_cup', 'SOC', 'soccer/usa.open', True),
    ('leagues_cup', 'SOC', 'soccer/concacaf.leagues.cup', True),
]
# Copas: neutral=True => sede neutral siempre (home_advantage = 0). Finales a partido único también se tratan como neutrales.
CUPS = {'fa_cup': {'neutral': False}, 'efl_cup': {'neutral': False}, 'community_shield': {'neutral': True},
        'copa_del_rey': {'neutral': False}, 'supercopa_espana': {'neutral': True}, 'uefa_super_cup': {'neutral': True},
        'us_open_cup': {'neutral': False}, 'leagues_cup': {'neutral': False}}
SUPER = {'community_shield', 'supercopa_espana', 'uefa_super_cup'}
SD = {'NFL': 13.5, 'NBA': 12.0, 'MLB': 4.4, 'SOC': 1.6, 'NHL': 2.3}
CAP = {'NFL': 28, 'NBA': 25, 'MLB': 9, 'SOC': 4, 'NHL': 6}
DEF_HFA = {'NFL': 2.5, 'NBA': 2.5, 'MLB': 0.3, 'SOC': 0.35, 'NHL': 0.25}
ALIAS = {"D-backs": "Diamondbacks"}
ODDS_KEYS = {'nfl': 'americanfootball_nfl', 'nba': 'basketball_nba'}
ODDS_REFRESH_HOURS = 6   # The Odds API gratis: 500 créditos/mes


def log(*a):
    print(*a, file=sys.stderr)


def get_json(url, retries=2):
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                body = r.read().decode('utf-8')
                j = json.loads(body)
                if len(DEBUG) < 15:
                    DEBUG.append({'url': url[:140].split('apiKey=')[0], 'ok': True, 'bytes': len(body),
                                  'keys': list(j.keys())[:8] if isinstance(j, dict) else 'lista'})
                return j
        except urllib.error.HTTPError as e:
            log('  aviso:', url[:90], '->', e)
            k = url.split('?')[0].split('apiKey=')[0] + ' -> ' + str(e)[:80]
            ERRS.setdefault(k, {'veces': 0, 'ejemplo': url[:160].split('apiKey=')[0]})['veces'] += 1
            if 400 <= e.code < 500 and e.code != 429:
                return None          # un 4xx no mejora reintentando
            time.sleep(1.5 * (i + 1))
        except Exception as e:
            log('  aviso:', url[:90], '->', e)
            k = url.split('?')[0].split('apiKey=')[0] + ' -> ' + str(e)[:80]
            ERRS.setdefault(k, {'veces': 0, 'ejemplo': url[:160].split('apiKey=')[0]})['veces'] += 1
            time.sleep(1.5 * (i + 1))
    return None


def load(name, default):
    try:
        with open(os.path.join(DATA, name), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def save(name, obj):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, name), 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))


# ---------- utilidades ----------
def parse_utc(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(dt.timezone.utc).replace(tzinfo=None)


def to_local(utc):
    return utc + dt.timedelta(hours=TZ)


def team_name(t, sport):
    if sport == 'SOC':
        n = t.get('displayName') or t.get('name') or '?'
    else:
        n = t.get('shortDisplayName') or t.get('name') or t.get('displayName') or '?'
    return ALIAS.get(n, n)


def am2dec(v):
    try:
        x = float(str(v).replace('+', ''))
    except Exception:
        return None
    if x == 0:
        return None
    return 1 + x / 100 if x > 0 else 1 + 100 / -x


def line_from_probs(sport, pH, pA, pD):
    """Línea del local (negativa = local favorito) a partir de probabilidades sin margen."""
    tot = pH + pA + (pD or 0)
    pp = (pH + (pD or 0) / 2) / tot
    pp = min(.995, max(.005, pp))
    margin = SD[sport] * NormalDist().inv_cdf(pp)
    st = .25 if sport in ('SOC', 'NHL') else .5
    return round(round(-margin / st) * st, 2) + 0.0


# ---------- ESPN ----------
RANGE_OK = True   # si ESPN rechaza los rangos de fechas, se pasa a pedir día por día


def scoreboard(path, d1, d2, optional=False):
    global RANGE_OK
    base = 'https://site.api.espn.com/apis/site/v2/sports/%s/scoreboard' % path
    if RANGE_OK:
        rng = '%s-%s' % (d1.strftime('%Y%m%d'), d2.strftime('%Y%m%d'))
        j = get_json('%s?dates=%s&limit=1000' % (base, rng)) or get_json('%s?dates=%s' % (base, rng))
        if j is not None:
            return j.get('events') or []
        if optional:
            return []                       # copa sin ruta/datos: no cambia el modo de petición de las demás
        RANGE_OK = False
        log('rangos de fechas rechazados: se pide día por día')
    evs, seen, d = [], set(), d1
    while d <= d2:
        j = get_json('%s?dates=%s' % (base, d.strftime('%Y%m%d')))
        for e in (j or {}).get('events') or []:
            if e.get('id') not in seen:
                seen.add(e.get('id')); evs.append(e)
        d += dt.timedelta(days=1)
    return evs


def parse_event(e):
    try:
        c = e['competitions'][0]
        side = {x['homeAway']: x for x in c['competitors']}
        h, a = side['home'], side['away']
    except Exception:
        return None
    st = (e.get('status') or {}).get('type') or {}
    return {'id': str(e.get('id')), 'date': e.get('date'), 'state': st.get('state'),
            'done': bool(st.get('completed')), 'h': h, 'a': a, 'c': c,
            'neutral': bool(c.get('neutralSite')),
            'round': ' '.join(str(n.get('headline') or '') for n in (c.get('notes') or [])).strip(),
            'stype': ((e.get('season') or {}).get('type'))}      # 3 = postemporada (si ESPN lo expone)


def is_neutral(key, p):
    """Sede neutral: marcada por ESPN, supercopas, o final a partido único (no semifinal)."""
    if p.get('neutral'):
        return True
    if key in CUPS:
        r = (p.get('round') or '').lower()
        return CUPS[key]['neutral'] or ('final' in r and 'semi' not in r and 'quarter' not in r and 'cuartos' not in r)
    return False


def season_start(sport, today, key=None):
    y, m = today.year, today.month
    if key == 'mls':                      # temporada de febrero a diciembre
        return dt.date(y if m >= 2 else y - 1, 2, 15)
    if sport == 'NHL':
        return dt.date(y if m >= 10 else y - 1, 10, 1)
    if sport == 'NFL':
        return dt.date(y if m >= 8 else y - 1, 9, 1)
    if sport == 'NBA':
        return dt.date(y if m >= 9 else y - 1, 10, 1)
    if sport == 'MLB':
        return dt.date(y if m >= 3 else y - 1, 3, 15)
    return dt.date(y if m >= 8 else y - 1, 8, 1)


def update_results(results, today):
    for key, sport, path, _ in LEAGUES:
        store = results.setdefault(key, {})
        boot = results.setdefault('_boot', {})
        start = today - dt.timedelta(days=5) if boot.get(key) else season_start(sport, today, key)
        end = today
        d = start
        while d <= end:
            d2 = min(d + dt.timedelta(days=13), end)
            for e in scoreboard(path, d, d2, optional=key in CUPS):
                p = parse_event(e)
                if not p or not p['done']:
                    continue
                try:
                    hs, as_ = int(float(p['h'].get('score'))), int(float(p['a'].get('score')))
                except Exception:
                    continue
                store[p['id']] = [p['date'], team_name(p['h']['team'], sport),
                                  team_name(p['a']['team'], sport), hs, as_, int(is_neutral(key, p))]
            d = d2 + dt.timedelta(days=1)
        boot[key] = True
        save('results.json', results)
        log('resultados', key, len(store))
    return results


# ---------- ratings ----------
def solve_ratings(games, sport, iters=400, lam=2.0, k_hfa=20):
    """Mínimos cuadrados regularizados. games: (local, visitante, margen, neutral)."""
    teams = {t for g in games for t in g[:2]}
    r = {t: 0.0 for t in teams}
    hfa = DEF_HFA[sport]
    cap = CAP[sport]
    gs = [(h, a, max(-cap, min(cap, m)), neu) for h, a, m, neu in games]
    if not gs:
        return {}, hfa
    for _ in range(iters):
        acc = {t: [0.0, 0] for t in teams}
        for h, a, m, neu in gs:
            hf = 0 if neu else hfa
            acc[h][0] += r[a] + m - hf; acc[h][1] += 1
            acc[a][0] += r[h] - m + hf; acc[a][1] += 1
        for t in teams:
            s, n = acc[t]
            r[t] = s / (n + lam)
        res = [(m - (r[h] - r[a])) for h, a, m, neu in gs if not neu]
        hfa = (sum(res) + k_hfa * DEF_HFA[sport]) / (len(res) + k_hfa)
    return {t: round(v, 2) for t, v in r.items()}, round(hfa, 2)


def compute_ratings(results):
    by_sport = {}
    for key, sport, _, _ in LEAGUES:
        for rec in results.get(key, {}).values():
            by_sport.setdefault(sport, []).append((rec[1], rec[2], rec[3] - rec[4], bool(rec[5])))
    ratings, hfa = {}, {}
    for sport, gs in by_sport.items():
        ratings[sport], hfa[sport] = solve_ratings(gs, sport)
    return ratings, hfa


# ---------- cuotas ----------
def _dig(o, *paths):
    for p in paths:
        cur = o
        try:
            for k in p:
                cur = cur[k]
            if cur not in (None, ''):
                return cur
        except Exception:
            continue
    return None


def parse_odds(c, h, a, sport):
    """Devuelve (línea_local|None, estimada, [pH,pA,pD]|None)."""
    o = (c.get('odds') or [None])[0]
    if not o:
        return None, False, None
    line, est = None, False
    if sport in ('NFL', 'NBA'):
        det = str(o.get('details') or '').strip()
        if det.upper() in ('EVEN', 'PK', 'PICK', 'PICK EM'):
            line = 0.0
        elif ' ' in det:
            fav, val = det.rsplit(' ', 1)
            try:
                val = float(val)
                if fav == h['team'].get('abbreviation'):
                    line = val
                elif fav == a['team'].get('abbreviation'):
                    line = -val
            except Exception:
                pass
        if line is None:
            v = _dig(o, ('pointSpread', 'home', 'close', 'line'), ('pointSpread', 'home', 'open', 'line'))
            try:
                line = float(str(v).replace('+', '')) if v is not None else None
            except Exception:
                line = None
    mlH = am2dec(_dig(o, ('homeTeamOdds', 'moneyLine'), ('moneyline', 'home', 'close', 'odds'), ('moneyline', 'home', 'open', 'odds')))
    mlA = am2dec(_dig(o, ('awayTeamOdds', 'moneyLine'), ('moneyline', 'away', 'close', 'odds'), ('moneyline', 'away', 'open', 'odds')))
    mlD = am2dec(_dig(o, ('drawOdds', 'moneyLine'), ('moneyline', 'draw', 'close', 'odds'), ('moneyline', 'draw', 'open', 'odds')))
    p = None
    if mlH and mlA:
        raw = [1 / mlH, 1 / mlA] + ([1 / mlD] if mlD else [])
        tot = sum(raw)
        p = [round(x / tot * 100, 1) for x in raw]
        if line is None:
            line = line_from_probs(sport, p[0], p[1], p[2] if len(p) > 2 else 0)
            est = True
    return line, est, p


def parse_ou(c):
    """Línea de totales (over/under) si el feed la trae; None si no."""
    o = (c.get('odds') or [None])[0]
    if not o:
        return None
    v = _dig(o, ('overUnder',), ('total', 'over', 'close', 'line'), ('total', 'over', 'open', 'line'))
    try:
        return float(str(v).lower().replace('o', '').replace('u', '').strip())
    except Exception:
        return None


def fetch_best_lines(cache, now):
    """Mejores líneas (varias casas) con The Odds API. Solo NFL y NBA, cada ODDS_REFRESH_HOURS."""
    key = os.environ.get('ODDS_API_KEY')
    out = cache.get('lines', {})
    if not key:
        return out, cache
    last = cache.get('at')
    if last and (now - parse_utc(last)).total_seconds() < ODDS_REFRESH_HOURS * 3600:
        return out, cache
    out = {}
    for lk, sk in ODDS_KEYS.items():
        url = 'https://api.the-odds-api.com/v4/sports/%s/odds/?regions=us&markets=spreads&oddsFormat=american&apiKey=%s' % (sk, key)
        j = get_json(url)
        for ev in j or []:
            hn, an = ev.get('home_team', ''), ev.get('away_team', '')
            hp, ap = [], []
            for bk in ev.get('bookmakers', []):
                for mk in bk.get('markets', []):
                    if mk.get('key') != 'spreads':
                        continue
                    for oc in mk.get('outcomes', []):
                        if oc.get('name') == hn and oc.get('point') is not None:
                            hp.append(oc['point'])
                        elif oc.get('name') == an and oc.get('point') is not None:
                            ap.append(-oc['point'])   # en perspectiva del local
            if hp and ap:
                out['%s|%s|%s' % (lk, hn.lower(), an.lower())] = {'line': median(hp), 'bestH': max(hp), 'bestA': min(ap), 'nb': len(hp)}
    return out, {'at': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'lines': out}


# ---------- lesionados ----------
STAT_MAP = {'out': 0, 'injured reserve': 0, 'suspension': 0, 'suspended': 0, 'doubtful': 1,
            'questionable': 2, 'day-to-day': 2, 'probable': 3}


def tier_for(sport, pos, name, stars):
    if name in stars.get(sport, []):
        return 1
    pos = (pos or '').upper()
    if sport == 'NFL':
        return 0 if pos == 'QB' else (4 if pos in ('K', 'P', 'LS') else 3)
    if sport == 'MLB':
        return 2 if pos in ('SP', 'P') else 3
    if sport == 'NHL':
        return 0 if pos in ('G', 'GK') else 3          # el portero pesa como el QB
    return 3


def fetch_injuries(path, sport, name_map, stars):
    j = get_json('https://site.api.espn.com/apis/site/v2/sports/%s/injuries' % path)
    out = {}
    for t in (j or {}).get('injuries', []) or []:
        disp = t.get('displayName') or (t.get('team') or {}).get('displayName')
        short = name_map.get(disp)
        if not short:
            continue
        for i in t.get('injuries', []) or []:
            ath = i.get('athlete') or {}
            status = str(i.get('status') or (i.get('type') or {}).get('description') or '').lower()
            if status not in STAT_MAP:
                continue
            nm = ath.get('displayName') or ath.get('fullName') or '?'
            pos = (ath.get('position') or {}).get('abbreviation')
            out.setdefault(short, []).append({'name': nm, 'tier': tier_for(sport, pos, nm, stars), 'st': STAT_MAP[status]})
    return out


# ---------- clima ----------
def geocode(city, geo):
    if city in geo:
        return geo[city]
    j = get_json('https://geocoding-api.open-meteo.com/v1/search?count=1&language=en&name=' + urllib.parse.quote(city))
    r = ((j or {}).get('results') or [None])[0]
    geo[city] = [r['latitude'], r['longitude']] if r else None
    return geo[city]


def weather_at(lat, lon, utc):
    url = ('https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&hourly=temperature_2m,wind_speed_10m,'
           'precipitation,snowfall&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=UTC&forecast_days=8' % (lat, lon))
    j = get_json(url)
    try:
        hh = j['hourly']
        target = utc.strftime('%Y-%m-%dT%H:00')
        i = hh['time'].index(target)
        precip = 's' if (hh['snowfall'][i] or 0) > 0.1 else ('r' if (hh['precipitation'][i] or 0) > 0.2 else '')
        return {'temp': round(hh['temperature_2m'][i]), 'wind': round(hh['wind_speed_10m'][i]), 'precip': precip}
    except Exception:
        return None


# ---------- principal ----------
def main():
    now = dt.datetime.utcnow()
    today = to_local(now).date()
    config = {}
    try:
        with open(os.path.join(ROOT, 'config.json'), encoding='utf-8') as f:
            config = json.load(f)
    except Exception:
        pass
    stars = config.get('stars', {})

    results = update_results(load('results.json', {}), today)
    save('results.json', results)
    ratings, hfa = compute_ratings(results)

    odds_cache = load('odds_cache.json', {})
    best, odds_cache = fetch_best_lines(odds_cache, now)
    save('odds_cache.json', odds_cache)
    geo = load('geo_cache.json', {})

    games = []
    inj_ok = {}
    for key, sport, path, wx in LEAGUES:
        evs = [parse_event(e) for e in scoreboard(path, today, today + dt.timedelta(days=DAYS_AHEAD), optional=key in CUPS)]
        evs = [p for p in evs if p and p['state'] == 'pre']
        name_map = {}
        for p in evs:
            for s in ('h', 'a'):
                t = p[s]['team']
                name_map[t.get('displayName')] = team_name(t, sport)
        inj = fetch_injuries(path, sport, name_map, stars) if sport != 'SOC' and evs else {}
        if sport != 'SOC' and evs:
            inj_ok[sport] = bool(inj)          # el feed de lesiones respondió con datos
        for p in evs:
            try:
                utc = parse_utc(p['date'])
            except Exception:
                continue
            loc = to_local(utc)
            if not (today <= loc.date() <= today + dt.timedelta(days=DAYS_AHEAD)):
                continue
            hn, an = team_name(p['h']['team'], sport), team_name(p['a']['team'], sport)
            g = {'l': key, 's': sport, 'd': loc.strftime('%Y-%m-%d'), 't': loc.strftime('%H:%M'), 'h': hn, 'a': an}
            if key in CUPS:
                g['cup'] = 1                # copa/supercopa: máx. 1u, riesgo de rotación en rondas tempranas
                if p.get('round'):
                    g['rd'] = p['round'][:40]
                if key in SUPER:
                    g['sup'] = 1
                if is_neutral(key, p):
                    g['nt'] = 1             # sede neutral: ventaja de local = 0
            if p.get('stype') == 3:
                g['po'] = 1                 # partido de playoffs (el motor no aplica viaje/descanso)
            line, est, pr = parse_odds(p['c'], p['h'], p['a'], sport)
            bl = best.get('%s|%s|%s' % (key, (p['h']['team'].get('displayName') or '').lower(), (p['a']['team'].get('displayName') or '').lower()))
            if bl:
                line, est = bl['line'], False
                g['bestH'], g['bestA'] = bl['bestH'], bl['bestA']
                if bl.get('nb'):
                    g['nb'] = bl['nb']
            if line is not None:
                g['line'], g['est'] = line, est
            if pr:
                g['p'] = pr
            ou = parse_ou(p['c'])
            if ou is not None:
                g['ou'] = ou
            ij = [dict(x, team='h') for x in inj.get(hn, [])] + [dict(x, team='a') for x in inj.get(an, [])]
            if ij:
                g['inj'] = ij
            venue = p['c'].get('venue') or {}
            if venue.get('indoor'):
                g['roof'] = 'D'
            elif wx and (utc - now).total_seconds() < 7 * 86400:
                addr = venue.get('address') or {}
                city = addr.get('city')
                if city:
                    ll = geocode(city, geo)
                    if ll:
                        w = weather_at(ll[0], ll[1], utc)
                        if w:
                            g.update(w)
            games.append(g)
        log('partidos', key, len([x for x in games if x['l'] == key]))
    save('geo_cache.json', geo)
    games.sort(key=lambda g: (g['d'], g['t']))
    save('slate.json', {'generated': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'tz': TZ, 'hfa': hfa, 'ratings': ratings, 'games': games,
                     'meta': {'inj_ok': inj_ok, 'odds_cache_at': odds_cache.get('at')}})
    save('debug.json', {'generated': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'python': sys.version.split()[0],
                        'partidos': len(games), 'errores': ERRS, 'ejemplos_ok': DEBUG})
    log('listo:', len(games), 'partidos')


if __name__ == '__main__':
    main()
