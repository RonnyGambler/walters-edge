#!/usr/bin/env python3
"""WolfEdge — registro transparente y automático de pronósticos (solo stdlib).
1) REGISTRA cada partido del slate con el motor Walters (backend/app/engine/walters_core.py); el pronóstico queda BLOQUEADO al registrarse.
2) LIQUIDA los partidos terminados (ESPN -> NHL/MLB/API-Football/TheSportsDB; si dos fuentes discrepan => 'disputado').
3) Publica docs/data/ledger/AAAA-MM.json|csv y docs/data/ledger_summary.json (los ve docs/registro.html). El historial de git es la prueba de fecha."""
import csv, datetime as dt, hashlib, importlib, io, json, math, os, re, sys, tempfile, types, unicodedata, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
LED = os.path.join(DATA, 'ledger')
ODDS_ASSUMED = 1.909          # -110: ESPN/Odds API (plan gratis) no dan el precio del hándicap => cuota SUPUESTA y declarada
BE = 1 / ODDS_ASSUMED
VERSION = 1
FIELDS = ['id', 'sport', 'league', 'date', 'time', 'home', 'away', 'tier', 'side', 'pick', 'line_home', 'line_source', 'p_raw', 'edge_pct', 'delta',
          'stake', 'registered_at', 'close_line_home', 'status', 'score', 'units', 'clv_pts', 'sources', 'hash']


# ------------------------------------------------------------------ motor (carga aislada: no ejecuta app/__init__ ni pide pydantic)
def load_engine():
    bk = os.path.join(ROOT, 'backend', 'app')
    for n, sub in (('wl_app', ''), ('wl_app.engine', 'engine'), ('wl_app.config', 'config'), ('wl_app.providers', 'providers')):
        if n not in sys.modules:
            m = types.ModuleType(n)
            m.__path__ = [os.path.join(bk, sub) if sub else bk]
            sys.modules[n] = m
    return importlib.import_module('wl_app.engine.walters_core'), importlib.import_module('wl_app.engine.calibration')


def jload(path, default):
    # Missing optional inputs may use a default; an existing corrupt file must stop
    # the ledger instead of being mistaken for an empty history.
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception as ex:
        raise ValueError('JSON inválido en %s: %s' % (path, ex)) from ex


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def iso(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


def pt(s):
    return dt.datetime.strptime(s, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)


def sport_of(lg):
    return {'nfl': 'NFL', 'nba': 'NBA', 'mlb': 'MLB', 'nhl': 'NHL'}.get(lg, 'SOC')


def norm(s):
    s = ''.join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn').lower()
    return ' '.join(t for t in re.sub(r'[^a-z0-9 ]', ' ', s).split() if t not in ('fc', 'cf', 'afc', 'sc', 'club', 'de', 'the'))


def same(a, b):
    a, b = norm(a), norm(b)
    return bool(a and b and (a == b or a in b or b in a or a.split()[-1] == b.split()[-1]))


# ------------------------------------------------------------------ entradas del motor desde el slate
def team_history(results):
    H = {}
    for lg, games in results.items():
        if lg.startswith('_') or not isinstance(games, dict):
            continue
        sp = sport_of(lg)
        for v in games.values():
            if isinstance(v, list) and len(v) >= 5 and v[3] is not None:
                t = pt(v[0].replace('Z', ':00Z') if len(v[0]) == 17 else v[0])
                H.setdefault((sp, v[1]), []).append((t, v[3] - v[4]))
                H.setdefault((sp, v[2]), []).append((t, v[4] - v[3]))
    for k in H:
        H[k].sort()
    return H


def rest_info(H, sp, team, kick):
    prev = [x for x in H.get((sp, team), []) if x[0] < kick]
    if not prev:
        return None, None
    t, mg = prev[-1]
    return int((kick - t).total_seconds() // 86400), max(0, -mg)


def players_from(inj, sport):
    out = []
    for i in inj or []:
        st = {0: 'Out', 1: 'Doubtful', 2: 'Questionable', 3: 'Probable'}.get(i.get('st'))
        v = {0: 5.0, 1: 3.0, 2: 2.0, 3: 0.5, 4: 0.0}.get(i.get('tier'), 0.5)
        bk = 2.5 if i.get('tier') == 0 else 0.0
        if st:
            out.append({'t': i.get('team'), 'v': v, 'bk': bk, 'st': st, 'key': i.get('tier') == 0})
    return out


def build_m(g, S, H, tz):
    sp, lg = g['s'], g['l']
    loc = dt.datetime.strptime(g['d'] + ' ' + g['t'], '%Y-%m-%d %H:%M').replace(tzinfo=dt.timezone.utc)
    kick = loc - dt.timedelta(hours=tz)
    roof = g.get('roof')
    outdoor = roof != 'D' and sp != 'NBA' and sp != 'NHL'
    rh, lh = rest_info(H, sp, g['h'], kick)
    ra, la = rest_info(H, sp, g['a'], kick)
    line = g.get('line')
    m = dict(id=None, date=iso(kick), sport=sp, lg=lg, comp=lg if lg in ('fa_cup', 'efl_cup', 'community_shield', 'copa_del_rey', 'supercopa_espana', 'uefa_super_cup', 'us_open_cup', 'leagues_cup') else None,
             rd=g.get('rd'), neutral=bool(g.get('nt')), po=bool(g.get('po')), line=None if line is None else -line, line_est=bool(g.get('est')),
             qb_ok=bool((S.get('meta', {}).get('inj_ok') or {}).get(sp, sp not in ('NFL', 'NHL'))), xg_ok=sp != 'SOC', xg_critical=sp == 'SOC',
             outdoor=outdoor, roof=roof, temp_f=g.get('temp'), temp_c=None if g.get('temp') is None else round((g['temp'] - 32) / 1.8, 1),
             tz_shift=0, rest_h=rh, rest_a=ra, loss_h=lh, loss_a=la)
    return m, kick


def forecast(W, params, g, S, H, tz, now):
    m, kick = build_m(g, S, H, tz)
    R = S.get('ratings', {}).get(g['s'], {})
    rl, rv = R.get(g['h']), R.get(g['a'])
    pl = players_from(g.get('inj'), g['s'])
    odds = {'home': ODDS_ASSUMED, 'away': ODDS_ASSUMED}
    strict = W.evaluate(m, 'spread', odds, rl, rv, pl, params)
    miss = [x for x in strict['p1']['missing']]
    ev = strict
    if miss and rl is not None and rv is not None and m['line'] is not None:      # pronóstico de REFERENCIA: se calcula igual, pero queda marcado incompleto
        rel = dict(m, line_est=False, xg_critical=False, qb_ok=True, outdoor=False)
        ev = W.evaluate(rel, 'spread', odds, rl, rv, pl, params)
        ev['p13'] = dict(ev['p13'], data_completeness=False)
        ev['units'] = 0.0
    return ev, miss, kick


def pick_text(g, side):
    if side == 'none' or g.get('line') is None:
        return 'Sin pronóstico'
    ln = g['line'] if side == 'home' else -g['line']
    return '%s %+g' % (g['h'] if side == 'home' else g['a'], ln)


def line_source(g):
    return 'espn+odds_api(%s casas)' % g['nb'] if g.get('nb') else ('estimada_desde_moneyline' if g.get('est') else 'espn')


def new_entry(W, params, g, S, H, tz, now):
    if g.get('line') is None:
        return None
    ev, miss, kick = forecast(W, params, g, S, H, tz, now)
    if kick <= now:
        return None
    p14 = ev['p14']
    side = ev['side']
    e = dict(id='%s|%s|%s|%s|%s' % (g['l'], g['d'], g['h'], g['a'], g['t']), v=VERSION, sport=g['s'], league=g['l'], date=g['d'], time=g['t'], kickoff_utc=iso(kick),
             home=g['h'], away=g['a'], market='spread', registered_at=iso(now), engine=os.environ.get('GITHUB_SHA', 'local')[:7],
             tier='oficial' if not miss and side != 'none' else ('referencia' if side != 'none' else 'sin_pronostico'), side=side, pick=pick_text(g, side), line_home=g['line'],
             line_source=line_source(g), line_real=not g.get('est'), odds_assumed=ODDS_ASSUMED, p_raw=p14.get('p_raw'), p_cal=p14.get('p_cal'),
             p_implied=p14.get('p_implied_novig'), edge_pct=p14.get('edge_pct'), stake=0.0, mode='solo_registro', calibrated=bool((ev.get('p9') or {}).get('calibrated')),
             delta=ev.get('p7'), margin=ev.get('p6'), rating_h=(S.get('ratings', {}).get(g['s'], {}) or {}).get(g['h']), rating_v=(S.get('ratings', {}).get(g['s'], {}) or {}).get(g['a']),
             flags=ev['p13'], missing=miss, close={'line_home': g['line'], 'at': iso(now)}, result={'status': 'pendiente'})
    e['hash'] = hashlib.sha256(json.dumps({k: e[k] for k in ('id', 'registered_at', 'side', 'line_home', 'p_raw', 'delta', 'margin', 'rating_h', 'rating_v', 'flags', 'missing', 'engine')},
                                          sort_keys=True).encode()).hexdigest()[:16]
    return e


# ------------------------------------------------------------------ liquidación
def one(v):
    return 1.0 if v > 1e-9 else (-1.0 if v < -1e-9 else 0.0)


def grade(side, line_home, hs, as_):
    """Hándicap con cuartos (fútbol): se divide la apuesta. Devuelve fracción de resultado en [-1,1] (+1 ganada completa, -1 perdida completa)."""
    mg = hs - as_
    sgn = 1 if side == 'home' else -1
    ln = line_home if side == 'home' else -line_home
    if abs(ln * 4) % 2 == 1:           # .25 / .75
        return (one(sgn * mg + ln - 0.25) + one(sgn * mg + ln + 0.25)) / 2
    return one(sgn * mg + ln)


STATUS = {1.0: 'ganada', 0.5: 'media_ganada', 0.0: 'nula', -0.5: 'media_perdida', -1.0: 'perdida'}


def units_of(frac):
    return round(frac * (ODDS_ASSUMED - 1) if frac > 0 else frac, 3)


def http_json(url, headers=None):
    try:
        req = urllib.request.Request(url, headers=dict({'User-Agent': 'WolfEdge-ledger/1'}, **(headers or {})))
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode('utf-8'))
    except Exception as ex:
        print('fuente no disponible:', url.split('?')[0], str(ex)[:80])
        return None


def src_nhl(d, sp):
    j = http_json('https://api-web.nhle.com/v1/score/%s' % d) if sp == 'NHL' else None
    return [dict(home=(x['homeTeam'].get('name') or {}).get('default') or x['homeTeam'].get('abbrev'), away=(x['awayTeam'].get('name') or {}).get('default') or x['awayTeam'].get('abbrev'),
                 hs=x['homeTeam'].get('score'), as_=x['awayTeam'].get('score')) for x in (j or {}).get('games', []) if x.get('gameState') in ('FINAL', 'OFF')]


def src_mlb(d, sp):
    j = http_json('https://statsapi.mlb.com/api/v1/schedule?sportId=1&date=%s' % d) if sp == 'MLB' else None
    return [dict(home=x['teams']['home']['team']['name'], away=x['teams']['away']['team']['name'], hs=x['teams']['home'].get('score'), as_=x['teams']['away'].get('score'))
            for dd in (j or {}).get('dates', []) for x in dd.get('games', []) if (x.get('status') or {}).get('abstractGameState') == 'Final']


def src_apifootball(d, sp):
    k = os.environ.get('APIFOOTBALL_KEY') or os.environ.get('API_FOOTBALL_KEY')
    if sp != 'SOC' or not k:
        return []
    j = http_json('https://v3.football.api-sports.io/fixtures?date=%s' % d, {'x-apisports-key': k})
    return [dict(home=x['teams']['home']['name'], away=x['teams']['away']['name'], hs=x['goals']['home'], as_=x['goals']['away'])
            for x in (j or {}).get('response', []) if (x.get('fixture', {}).get('status') or {}).get('short') in ('FT', 'AET', 'PEN')]


def src_sportsdb(d, sp):
    name = {'SOC': 'Soccer', 'NBA': 'Basketball', 'NFL': 'American%20Football', 'NHL': 'Ice%20Hockey', 'MLB': 'Baseball'}[sp]
    j = http_json('https://www.thesportsdb.com/api/v1/json/3/eventsday.php?d=%s&s=%s' % (d, name))
    out = []
    for x in (j or {}).get('events') or []:
        try:
            if str(x.get('strStatus') or '').lower() in ('match finished', 'ft', 'aot', 'finished') and x.get('intHomeScore') not in (None, ''):
                out.append(dict(home=x['strHomeTeam'], away=x['strAwayTeam'], hs=int(x['intHomeScore']), as_=int(x['intAwayScore'])))
        except Exception:
            pass
    return out


FALLBACKS = (('nhl_api', src_nhl), ('mlb_statsapi', src_mlb), ('api_football', src_apifootball), ('thesportsdb', src_sportsdb))


def finals_for(e, results, cache, fallbacks):
    """Lista de (fuente, hs, as) para el partido, de todas las fuentes que lo tengan terminado."""
    out = []
    kick = pt(e['kickoff_utc'])
    for v in (results.get(e['league']) or {}).values():
        if isinstance(v, list) and len(v) >= 5 and v[3] is not None and same(v[1], e['home']) and same(v[2], e['away']):
            try:
                t = pt(v[0] if len(v[0]) > 17 else v[0].replace('Z', ':00Z'))
            except Exception:
                continue
            if abs((t - kick).total_seconds()) < 36 * 3600:
                out.append(('espn', v[3], v[4]))
                break
    if kick + dt.timedelta(hours=3) < utcnow() or fallbacks is not None:
        for d in sorted({kick.strftime('%Y-%m-%d'), (kick + dt.timedelta(hours=6)).strftime('%Y-%m-%d')}):
            for name, fn in (fallbacks if fallbacks is not None else FALLBACKS):
                key = (name, e['sport'], d)
                if key not in cache:
                    cache[key] = fn(d, e['sport'])
                for x in cache[key]:
                    if x['hs'] is not None and x['as_'] is not None and same(x['home'], e['home']) and same(x['away'], e['away']):
                        out.append((name, int(x['hs']), int(x['as_'])))
    return out


def settle(e, results, cache, now, fallbacks=None):
    if (e['result'] or {}).get('status') not in ('pendiente', 'sin_resultado'):
        return False
    kick = pt(e['kickoff_utc'])
    if kick + dt.timedelta(hours=1.5) > now:
        return False
    fin = finals_for(e, results, cache, fallbacks)
    if not fin:
        if now - kick > dt.timedelta(days=4):
            e['result'] = {'status': 'sin_resultado', 'note': 'ninguna fuente devolvió el marcador en 4 días; no cuenta'}
            return True
        return False
    scores = {(h, a) for _, h, a in fin}
    srcs = list(dict.fromkeys(s for s, _, _ in fin))
    if len(scores) > 1:
        e['result'] = {'status': 'disputado', 'sources': srcs, 'scores': sorted('%d-%d' % s for s in scores), 'note': 'las fuentes discrepan; no cuenta hasta resolver'}
        return True
    hs, as_ = fin[0][1], fin[0][2]
    if e['side'] == 'none':
        e['result'] = {'status': 'sin_pronostico', 'score': '%d-%d' % (hs, as_), 'sources': srcs}
        return True
    fr = grade(e['side'], e['line_home'], hs, as_)
    mg = (hs - as_) + e['line_home'] if e['side'] == 'home' else -((hs - as_) + e['line_home'])
    e['result'] = {'status': STATUS[fr], 'label': 'positivo' if fr > 0 else ('negativo' if fr < 0 else 'neutro'), 'score': '%d-%d' % (hs, as_), 'home_score': hs,
                   'away_score': as_, 'margin_vs_line': round(mg, 2), 'units': units_of(fr), 'sources': srcs, 'settled_at': iso(now)}
    cl = e.get('close') or {}
    if cl.get('line_home') is not None:
        e['result']['clv_pts'] = round((e['line_home'] - cl['line_home']) * (1 if e['side'] == 'home' else -1), 2)
    return True


# ------------------------------------------------------------------ almacenamiento + resumen
def mpath(month, ext='json'):
    return os.path.join(LED, month + '.' + ext)


def atomic_write(path, content):
    """Replace one ledger artifact atomically; a crash must not truncate its prior version."""
    directory = os.path.dirname(path) or '.'
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + os.path.basename(path) + '.', suffix='.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def validate_month_name(month):
    if not isinstance(month, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        raise ValueError('Mes de ledger inválido: %r' % (month,))
    return month


def validate_entry(entry, month):
    required = {
        'id', 'v', 'sport', 'league', 'date', 'time', 'kickoff_utc',
        'home', 'away', 'tier', 'side', 'pick', 'line_home', 'line_source',
        'registered_at', 'stake', 'hash', 'result', 'flags', 'missing',
        'close', 'engine',
    }
    if not isinstance(entry, dict) or not required.issubset(entry):
        raise ValueError('Entrada de ledger incompleta en %s' % month)
    if not isinstance(entry['id'], str) or not entry['id'].strip():
        raise ValueError('ID de ledger inválido en %s' % month)
    if entry['v'] != VERSION or entry['sport'] not in ('SOC', 'NBA', 'NFL', 'MLB', 'NHL'):
        raise ValueError('Versión/deporte de ledger inválido para %s' % entry['id'])
    if entry['tier'] not in ('oficial', 'referencia', 'sin_pronostico') or entry['side'] not in ('home', 'away', 'none'):
        raise ValueError('Tier/lado de ledger inválido para %s' % entry['id'])
    if not all(isinstance(entry[k], str) and entry[k].strip() for k in ('league', 'date', 'time', 'home', 'away', 'pick', 'line_source', 'engine')):
        raise ValueError('Metadatos de ledger inválidos para %s' % entry['id'])
    try:
        dt.datetime.strptime(entry['date'], '%Y-%m-%d')
        dt.datetime.strptime(entry['time'], '%H:%M')
        kickoff = pt(entry['kickoff_utc'])
        pt(entry['registered_at'])
    except (TypeError, ValueError):
        raise ValueError('Fechas de ledger inválidas para %s' % entry['id']) from None
    if entry['date'][:7] != month:
        raise ValueError('Entrada fuera del mes de ledger %s: %s' % (month, entry['id']))
    if not isinstance(entry['flags'], dict) or not isinstance(entry['missing'], list) or not isinstance(entry['close'], dict):
        raise ValueError('Provenance de ledger inválida para %s' % entry['id'])
    if isinstance(entry['stake'], bool) or not isinstance(entry['stake'], (int, float)) or entry['stake'] != 0:
        raise ValueError('El ledger paper debe conservar stake=0 para %s' % entry['id'])
    for key in ('line_home', 'p_raw', 'p_cal', 'p_implied', 'edge_pct', 'delta', 'margin'):
        value = entry.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError('Valor numérico inválido (%s) para %s' % (key, entry['id']))
        if key in ('p_raw', 'p_cal', 'p_implied') and not 0 <= value <= 1:
            raise ValueError('Probabilidad fuera de [0,1] para %s' % entry['id'])
        if key == 'edge_pct' and not -100 <= value <= 100:
            raise ValueError('Edge fuera de rango para %s' % entry['id'])
    result = entry['result']
    if not isinstance(result, dict) or result.get('status') not in (
        set(STATUS.values()) | {'pendiente', 'disputado', 'sin_resultado', 'sin_pronostico'}
    ):
        raise ValueError('Resultado de ledger inválido para %s' % entry['id'])
    hash_fields = ('id', 'registered_at', 'side', 'line_home', 'p_raw', 'delta', 'margin', 'rating_h', 'rating_v', 'flags', 'missing', 'engine')
    expected_hash = hashlib.sha256(json.dumps(
        {key: entry.get(key) for key in hash_fields}, sort_keys=True
    ).encode()).hexdigest()[:16]
    if not isinstance(entry['hash'], str) or not re.fullmatch(r'[0-9a-f]{16}', entry['hash']) or entry['hash'] != expected_hash:
        raise ValueError('Hash de ledger inválido para %s' % entry['id'])


def load_month(month):
    validate_month_name(month)
    payload = jload(mpath(month), {'month': month, 'entries': []})
    if not isinstance(payload, dict) or payload.get('month') != month or not isinstance(payload.get('entries'), list):
        raise ValueError('Formato de ledger mensual inválido: %s' % mpath(month))
    seen = set()
    for entry in payload['entries']:
        validate_entry(entry, month)
        if entry['id'] in seen:
            raise ValueError('ID duplicado en ledger mensual %s: %s' % (month, entry['id']))
        seen.add(entry['id'])
    return payload['entries']


def save_month(month, entries):
    os.makedirs(LED, exist_ok=True)
    entries.sort(key=lambda x: (x['kickoff_utc'], x['id']))
    body = '{"month":"%s","entries":[\n%s\n]}\n' % (
        month,
        ',\n'.join(json.dumps(x, ensure_ascii=False, separators=(',', ':')) for x in entries),
    )
    atomic_write(mpath(month), body)

    buffer = io.StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(FIELDS)
    for x in entries:
        r = x.get('result') or {}
        writer.writerow([x['id'], x['sport'], x['league'], x['date'], x['time'], x['home'], x['away'], x['tier'], x['side'], x['pick'], x['line_home'], x['line_source'], x['p_raw'],
                         x['edge_pct'], x['delta'], x['stake'], x['registered_at'], (x.get('close') or {}).get('line_home'), r.get('status'), r.get('score'), r.get('units'),
                         r.get('clv_pts'), '+'.join(r.get('sources') or []), x['hash']])
    atomic_write(mpath(month, 'csv'), buffer.getvalue())


def wilson(w, n, z=1.96):
    if not n:
        return [None, None]
    p = w / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    s = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((c - s) / d, 4), round((c + s) / d, 4)]


def stats(es):
    done = [x for x in es if (x.get('result') or {}).get('status') in STATUS.values()]
    w = sum(max(0, {'ganada': 1, 'media_ganada': .5}.get(x['result']['status'], 0)) for x in done)
    l = sum({'perdida': 1, 'media_perdida': .5}.get(x['result']['status'], 0) for x in done)
    n = w + l
    u = sum(x['result']['units'] for x in done)
    clv = [x['result']['clv_pts'] for x in done if 'clv_pts' in x['result']]
    return {'registrados': len(es), 'pendientes': sum(1 for x in es if (x.get('result') or {}).get('status') == 'pendiente'), 'liquidados': len(done), 'ganadas': w, 'perdidas': l,
            'nulas': sum(1 for x in done if x['result']['status'] == 'nula'), 'acierto': round(w / n, 4) if n else None, 'ic95': wilson(w, n), 'unidades': round(u, 2),
            'roi_pct': round(100 * u / len(done), 2) if done else None, 'clv_medio_pts': round(sum(clv) / len(clv), 3) if clv else None, 'disputados': sum(1 for x in es if (x.get('result') or {}).get('status') == 'disputado')}


def summary(allent, now):
    by_day = {}
    for x in allent:
        by_day.setdefault(x['date'], []).append(x)
    return {'generated': iso(now), 'version': VERSION, 'breakeven': round(BE, 4), 'odds_assumed': ODDS_ASSUMED,
            'reglas': ['Un pronóstico se bloquea al registrarse (hash + historial de git); solo se actualiza la línea de cierre para medir CLV.',
                       'Cuota supuesta -110 (1.909): las fuentes gratuitas no dan el precio del hándicap. Unidades = 1u plano por pronóstico, NO dinero real.',
                       "Tier 'oficial' = datos completos. Tier 'referencia' = pronóstico calculado con datos incompletos o línea estimada (fútbol sin xG, NHL/MLB sin línea real).",
                       'Solo registro: stake 0 hasta que la calibración demuestre ventaja con datos reales.',
                       'Liquidación con varias fuentes; si discrepan queda "disputado" y no cuenta.'],
            'total': stats(allent), 'por_tier': {t: stats([x for x in allent if x['tier'] == t]) for t in ('oficial', 'referencia')},
            'por_deporte': {s: stats([x for x in allent if x['sport'] == s]) for s in sorted({x['sport'] for x in allent})},
            'por_dia': [dict(stats(v), fecha=d) for d, v in sorted(by_day.items())][-120:], 'meses': sorted(f[:-5] for f in os.listdir(LED) if f.endswith('.json')) if os.path.isdir(LED) else []}


def run(now=None, fallbacks=None, slate=None, results=None):
    now = now or utcnow()
    S = slate if slate is not None else jload(os.path.join(DATA, 'slate.json'), {})
    R = results if results is not None else jload(os.path.join(DATA, 'results.json'), {})
    W, cal = load_engine()
    params = cal.load_params()
    tz = S.get('tz', -5)
    H = team_history(R)
    months = {}

    def mon(m):
        if m not in months:
            months[m] = load_month(m)
        return months[m]
    cur = now.strftime('%Y-%m')
    prev = (now.replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m')
    mon(cur), mon(prev)
    games = S.get('games', [])
    if not isinstance(games, list):
        raise ValueError('slate.games debe ser una lista')
    # Preload every month represented in the slate, including next month.
    # Otherwise future-month entries are invisible to the ID index and each
    # scheduled run can register the same fixture again.
    for game in games:
        if not isinstance(game, dict) or not isinstance(game.get('d'), str):
            raise ValueError('fixture del slate sin fecha válida')
        try:
            dt.datetime.strptime(game['d'], '%Y-%m-%d')
        except ValueError:
            raise ValueError('fecha inválida en slate: %r' % game.get('d')) from None
        mon(game['d'][:7])
    idx = {}
    for month, entries in months.items():
        for entry in entries:
            if entry['id'] in idx:
                raise ValueError(
                    'ID de fixture duplicado entre meses %s y %s: %s'
                    % (idx[entry['id']]['_ledger_month'], month, entry['id'])
                )
            entry['_ledger_month'] = month
            idx[entry['id']] = entry
    for entries in months.values():
        for entry in entries:
            entry.pop('_ledger_month', None)
    nw = upd = 0
    for g in games:
        gid = '%s|%s|%s|%s|%s' % (g['l'], g['d'], g['h'], g['a'], g['t'])
        e = idx.get(gid)
        if e is None:
            e = new_entry(W, params, g, S, H, tz, now)
            if e:
                mon(g['d'][:7]).append(e)
                idx[gid] = e
                nw += 1
        elif pt(e['kickoff_utc']) > now and g.get('line') is not None:
            e['close'] = {'line_home': g['line'], 'at': iso(now)}      # solo la línea de cierre; el pronóstico NO cambia
            upd += 1
    cache, st = {}, 0
    for es in months.values():
        for e in es:
            st += settle(e, R, cache, now, fallbacks)
    for m, es in months.items():
        if es or os.path.exists(mpath(m)):
            save_month(m, es)
    allent = [x for f in sorted(os.listdir(LED)) if f.endswith('.json') for x in load_month(f[:-5])] if os.path.isdir(LED) else []
    atomic_write(
        os.path.join(DATA, 'ledger_summary.json'),
        json.dumps(summary(allent, now), ensure_ascii=False, indent=1) + '\n',
    )
    print('registro: %d nuevos, %d líneas de cierre, %d liquidados, total %d' % (nw, upd, st, len(allent)))
    return allent


if __name__ == '__main__':
    run()
