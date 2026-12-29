#!/usr/bin/env node
/* WolfEdge — Registro v2 (solo Node, sin dependencias).
   Qué hace: toma cada pronóstico que ya registró scripts/ledger.py (motor Python) y, ANTES de que empiece el partido, lo "sella" con
   lo que habría decidido el motor v2 de docs/top5.js (EV, cuota, probabilidad, unidades, apostar sí/no). Así el historial público mide
   la misma fórmula que muestra la página. Después de liquidado el partido, publica el resultado de esas decisiones.
   Reglas: (1) un sello nunca se modifica ni se crea después del inicio del partido (sin mirar el resultado); (2) no toca los archivos de
   ledger.py: escribe en docs/data/ledger_v2/AAAA-MM.json y docs/data/ledger_v2_summary.json; (3) es paper trading: no es dinero real.
   Límite: el registro solo contiene hándicap; totales y moneyline del Top 5 aún no se registran. */
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');
function atomicWrite(file, content) {
  const dir = path.dirname(file);
  const temp = path.join(dir, '.' + path.basename(file) + '.' + process.pid + '.' + process.hrtime.bigint().toString() + '.tmp');
  let fd = null;
  try {
    fd = fs.openSync(temp, 'wx');
    fs.writeFileSync(fd, content, 'utf8');
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = null;
    fs.renameSync(temp, file);
  } catch (error) {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch (_) {}
    }
    try { fs.unlinkSync(temp); } catch (_) {}
    throw error;
  }
}

const jload = (p, d) => {
  if (!fs.existsSync(p)) return d; // Defaults are only for genuinely absent optional files.
  try { return JSON.parse(fs.readFileSync(p, 'utf8')); }
  catch (e) { throw new Error('Invalid JSON in ' + p + ': ' + e.message); }
};
const ROOT = path.resolve(__dirname, '..');
const ENGINE_VERSION = '2.0.0';
const FRESH_MIN = 20;                       // un CLV es "fresco" si la última línea guardada es de ≤20 min antes del inicio
const FRAC = { ganada: 1, media_ganada: 0.5, nula: 0, media_perdida: -0.5, perdida: -1 };

const iso = t => new Date(t).toISOString().replace(/\.\d+Z$/, 'Z');
const rnd = (x, k) => (x == null || !isFinite(x) ? null : Math.round(x * Math.pow(10, k)) / Math.pow(10, k));

/* carga aislada del motor: top5.js solo declara funciones, no necesita navegador */
function loadEngine(file) {
  const code = fs.readFileSync(file, 'utf8');
  const ctx = { console, Math, Date, JSON, Set, Map, Object, Array, String, Number, isNaN, n: x => +x, has: x => x != null && x !== '' && !isNaN(+x) };
  vm.createContext(ctx);
  vm.runInContext(code + '\n;globalThis.__T5 = T5;', ctx);
  return ctx.__T5;
}

function stamp(T5, e, sg, now) {
  const C = T5.CFG[e.sport];
  if (!C) return null;
  const g = { sport: e.sport, home: e.home, away: e.away, line: e.line_home, est: !e.line_real, p: sg && sg.p };
  const m = T5.evalSpreadGame(g, { margin: e.margin, side: e.side, bl: e.line_home });
  const base = { ver: ENGINE_VERSION, at: iso(now) };
  if (!m.ok) return Object.assign(base, { ok: false, miss: m.miss, bet: false, units: 0 });
  const units = T5.stake(m.ev, m.vr, T5.RISK.CAP_U);
  const inRange = m.ev >= C.minEV && m.ev <= T5.RISK.EV_CAP;
  return Object.assign(base, { ok: true, ev: rnd(m.ev, 4), odds: rnd(m.odds, 3), p: rnd(m.pEq, 4), mm: rnd(m.Mm, 3), ms: rnd(m.Ms, 3), units: inRange ? units : 0,
    bet: inRange && units > 0, min_ev: C.minEV, ev_cap: T5.RISK.EV_CAP });
}

function wilson(w, n, z) {
  z = z || 1.96;
  if (!n) return [null, null];
  const p = w / n, d = 1 + z * z / n, c = p + z * z / (2 * n), s = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n));
  return [rnd((c - s) / d, 4), rnd((c + s) / d, 4)];
}

/* rows = [{e: entrada del registro, v: sello v2}] ; solo cuentan los liquidados con estado conocido */
function agg(rows) {
  let w = 0, l = 0, staked = 0, pnl = 0, n = 0;
  const clv = [], clvF = [];
  rows.forEach(({ e, v }) => {
    const st = e.result && e.result.status, fr = FRAC[st];
    if (fr === undefined) return;
    n++;
    if (fr > 0) w += fr; else if (fr < 0) l += -fr;
    const u = v.units || 0;
    staked += u;
    pnl += u * (fr > 0 ? fr * ((v.odds || 1.91) - 1) : fr);
    if (e.result.clv_pts != null) {
      clv.push(e.result.clv_pts);
      const age = e.close && e.close.at && e.kickoff_utc ? (Date.parse(e.kickoff_utc) - Date.parse(e.close.at)) / 60000 : null;
      if (age != null && age <= FRESH_MIN) clvF.push(e.result.clv_pts);
    }
  });
  const dec = w + l, mean = a => (a.length ? rnd(a.reduce((x, y) => x + y, 0) / a.length, 3) : null);
  return { liquidados: n, ganadas: w, perdidas: l, acierto: dec ? rnd(w / dec, 4) : null, ic95: wilson(w, dec), unidades_apostadas: rnd(staked, 2), pnl_unidades: rnd(pnl, 2),
    roi_pct: staked ? rnd(100 * pnl / staked, 2) : null, clv_medio_pts: mean(clv), clv_n: clv.length, clv_fresco_pts: mean(clvF), clv_fresco_n: clvF.length };
}

function readLedger(dir) {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir).filter(f => /^\\d{4}-\\d{2}\\.json$/.test(f)).sort().reduce((a, f) => {
    const file = path.join(dir, f), payload = jload(file, null);
    if (!payload || !Array.isArray(payload.entries)) throw new Error('Invalid ledger schema in ' + file);
    return a.concat(payload.entries);
  }, []);
}

function run(opt) {
  opt = opt || {};
  const root = opt.root || ROOT, data = path.join(root, 'docs', 'data'), led = path.join(data, 'ledger'), out = path.join(data, 'ledger_v2');
  const now = opt.now ? new Date(opt.now).getTime() : Date.now();
  const T5 = loadEngine(opt.engine || path.join(root, 'docs', 'top5.js'));
  const S = opt.slate || jload(path.join(data, 'slate.json'), {}), R = opt.results || jload(path.join(data, 'results.json'), {});
  T5.build(R);
  const sg = {};
  (S.games || []).forEach(g => { sg[[g.l, g.d, g.h, g.a, g.t].join('|')] = g; });
  const entries = readLedger(led);
  const byMonth = {};
  fs.mkdirSync(out, { recursive: true });
  const stamps = {};
  fs.readdirSync(out).filter(f => /^\d{4}-\d{2}\.json$/.test(f)).forEach(f => {
    const file = path.join(out, f), j = jload(file, null);
    if (!j || !j.stamps || typeof j.stamps !== 'object' || Array.isArray(j.stamps)) {
      throw new Error('Invalid ledger_v2 schema in ' + file);
    }
    byMonth[f.slice(0, 7)] = j.stamps;
    Object.assign(stamps, j.stamps);
  });
  let nw = 0;
  entries.forEach(e => {
    if (stamps[e.id]) return;                                                   // un sello no se modifica
    if (e.side === 'none' || e.margin == null || e.line_home == null) return;
    if (Date.parse(e.kickoff_utc) <= now) return;                               // nunca después del inicio
    const v = stamp(T5, e, sg[e.id], now);
    if (!v) return;
    const mo = String(e.date).slice(0, 7);
    (byMonth[mo] = byMonth[mo] || {})[e.id] = v;
    stamps[e.id] = v;
    nw++;
  });
  Object.keys(byMonth).forEach(mo => {
    const ids = Object.keys(byMonth[mo]).sort();
    const body = '{"month":"' + mo + '","stamps":{\n' + ids.map(i => JSON.stringify(i) + ':' + JSON.stringify(byMonth[mo][i])).join(',\n') + '\n}}\n';
    const p = path.join(out, mo + '.json');
    if (!fs.existsSync(p) || fs.readFileSync(p, 'utf8') !== body) atomicWrite(p, body);
  });
  const rows = entries.filter(e => stamps[e.id]).map(e => ({ e, v: stamps[e.id] }));
  const bet = rows.filter(r => r.v.bet), nob = rows.filter(r => !r.v.bet && r.v.ok);
  const by = (arr, f) => { const o = {}; arr.forEach(r => { (o[f(r)] = o[f(r)] || []).push(r); }); const res = {}; Object.keys(o).sort().forEach(k => { res[k] = agg(o[k]); }); return res; };
  const summary = {
    generated: iso(now), engine: ENGINE_VERSION,
    reglas: ['Paper trading del motor v2: cada pronóstico se sella antes del inicio del partido y nunca se modifica.',
      'Cuota supuesta 1.91 en hándicap (las fuentes gratuitas no dan el precio). Las unidades son del Top 5 (¼ Kelly, 0.5u a 2u), NO dinero real.',
      '"apostaria" = EV dentro del rango del deporte (mínimo 2.5-3 % y máximo 8 %). "no_apostaria" = grupo de control.',
      'CLV "fresco" = la última línea guardada es de ≤' + FRESH_MIN + ' min antes del inicio; el CLV general usa la última captura (hasta ~30 min antes).',
      'Solo hándicap: totales y moneyline aún no se registran.'],
    sellados: rows.length, nuevos_en_esta_ejecucion: nw, pendientes_apostaria: bet.filter(r => !(r.e.result && FRAC[r.e.result.status] !== undefined)).length,
    apostaria: agg(bet), no_apostaria: agg(nob), por_deporte: by(bet, r => r.e.sport), por_tier: by(bet, r => r.e.tier)
  };
  atomicWrite(path.join(data, 'ledger_v2_summary.json'), JSON.stringify(summary, null, 1) + '\n');
  console.log('registro v2: ' + nw + ' sellos nuevos, ' + rows.length + ' en total, ' + bet.length + ' "apostaria"');
  return { summary, stamps };
}

if (require.main === module) run();
module.exports = { run, stamp, agg, wilson, loadEngine, atomicWrite };
