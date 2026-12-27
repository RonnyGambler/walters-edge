/* WolfEdge (by Ronny Aragón Ysalgue) — Top 5 del Día, detalle de partido y calidad de datos.  Motor v2.1
   Se carga ANTES del script principal (solo declara funciones); usa S, SP, SLATE, analyze(), TEAMS... en tiempo de ejecución.
   Fórmula (por deporte, ver T5.CFG): M* = M_mercado + λ·(M_modelo − M_mercado) → p = distribución del deporte → EV = p·cuota − 1
   → tamaño = ¼ Kelly (0.5u–1u). Si faltan datos clave no se genera pick: no se inventan valores.
   COMPLIANCE: esta página NO coloca apuestas; solo analiza y recomienda. Respeta los Términos de cada fuente de datos. */
'use strict';
const T5 = {
  VERSION: '2.1.0',
  IDX: {}, ALL: {}, TOT: {}, LED: {}, loaded: false,
  F: { sport: '', market: '', units: 0, conf: '', value: true },
  ov: { h: '', a: '' }, h2hHome: false, modal: null, last: null,
  CAP_Q: 85,
  W: { completeness: 35, liquidity: 25, consistency: 15, freshness: 15, sanity: 10 },
  MIN_CONF: 50, HOURS: 36, SIZE: 5
};
/* Parámetros de riesgo. Son puntos de partida: calibrar con el registro (CLV y Brier) antes de subirlos. */
T5.RISK = { KELLY: 0.25, CAP_U: 1, UNIT: 0.01, EV_CAP: 0.08, FLAT_ODDS: 1.91, ML_MARGIN: 0.045, SIGMA_MODEL: 0.22, TOT_SD_INFLATE: 1.15, MIN_TOT_N: 8 };
/* Configuración por deporte:
   dist  = distribución del margen (normal sobre enteros, o Skellam = diferencia de dos Poisson para deportes de goles/carreras)
   sd    = desviación típica del margen · lambda = cuánto se confía en el modelo frente al mercado (0 = solo mercado, 1 = solo modelo)
   keys  = multiplicadores de masa en márgenes clave (NFL: 3 y 7) · minEV = EV mínimo para apostar · tot = distribución de los totales
   tie   = qué pasa si el marcador queda empatado en moneyline ('loss' en fútbol a 90 min; 'coin' = prórroga/shootout 50-50) */
T5.CFG = {
  NFL: { dist: 'normal', sd: 13.5, lambda: 0.20, minEV: 0.025, keys: { 3: 1.35, 7: 1.10 }, tot: 'normal', tie: 'coin' },
  NBA: { dist: 'normal', sd: 12, lambda: 0.20, minEV: 0.025, keys: null, tot: 'normal', tie: 'coin' },
  MLB: { dist: 'skellam', sd: 4.4, lambda: 0.20, minEV: 0.03, keys: null, tot: 'normal', tie: 'coin' },
  NHL: { dist: 'skellam', sd: 2.3, lambda: 0.15, minEV: 0.03, keys: null, tot: 'poisson', tie: 'coin' },
  SOC: { dist: 'skellam', sd: 1.6, lambda: 0.15, minEV: 0.03, keys: null, tot: 'poisson', tie: 'loss' }
};
const t5esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const t5r1 = x => Math.round(x * 10) / 10;
const t5f = x => (x > 0 ? '+' : '') + t5r1(x);
const t5clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
const T5_SPORT = lg => ({ nfl: 'NFL', nba: 'NBA', mlb: 'MLB', nhl: 'NHL' }[lg] || 'SOC');

/* ------------------------------------------------------------------ matemática pura (sin DOM) */
T5.phi = x => {                                  // CDF normal estándar (Abramowitz-Stegun 7.1.26, error < 1.5e-7)
  const z = Math.abs(x) / Math.SQRT2, t = 1 / (1 + 0.3275911 * z);
  const y = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z);
  return x >= 0 ? 0.5 * (1 + y) : 0.5 * (1 - y);
};
/* normal discretizada sobre enteros: {lo, p[]}; keys = multiplicadores por |margen| (se renormaliza) */
T5.pmfNormal = function (mu, sd, keys) {
  const lo = Math.floor(mu - 6 * sd) - 1, hi = Math.ceil(mu + 6 * sd) + 1, p = [];
  for (let k = lo; k <= hi; k++) {
    let v = T5.phi((k + 0.5 - mu) / sd) - T5.phi((k - 0.5 - mu) / sd);
    if (keys && keys[Math.abs(k)]) v *= keys[Math.abs(k)];
    p.push(v);
  }
  const s = p.reduce((x, y) => x + y, 0);
  return { lo, p: p.map(v => v / s) };
};
T5.poisson = function (lam, N) { const p = [Math.exp(-lam)]; for (let k = 1; k <= N; k++) p.push(p[k - 1] * lam / k); return p; };
/* margen local − visitante cuando cada equipo anota Poisson(λ) */
T5.pmfSkellam = function (lh, la) {
  const m = Math.max(lh, la), N = Math.ceil(m + 8 * Math.sqrt(m) + 10), ph = T5.poisson(lh, N), pa = T5.poisson(la, N), p = [];
  for (let d = -N; d <= N; d++) {
    let s = 0;
    for (let y = Math.max(0, -d); y <= N && y + d <= N; y++) s += pa[y] * ph[y + d];
    p.push(s);
  }
  const t = p.reduce((x, y) => x + y, 0);
  return { lo: -N, p: p.map(v => v / t) };
};
T5.pmfMargin = function (sp, M, T) {
  const C = T5.CFG[sp];
  if (C.dist === 'normal') return T5.pmfNormal(M, C.sd * Math.sqrt(1 + T5.RISK.SIGMA_MODEL * T5.RISK.SIGMA_MODEL), C.keys);
  return T5.pmfSkellam(Math.max(0.05, (T + M) / 2), Math.max(0.05, (T - M) / 2));
};
T5.lineSplit = l => (Math.abs(l * 2 - Math.round(l * 2)) < 1e-9 ? [l] : [l - 0.25, l + 0.25]);   // líneas de cuarto (±.25/.75) = mitad y mitad
T5.payoff = (x, odds, tie) => (x > 1e-9 ? odds - 1 : x < -1e-9 ? -1 : (tie === 'loss' ? -1 : tie === 'coin' ? 0.5 * (odds - 1) - 0.5 : 0));
T5.evalPmf = function (pmf, pay) {
  let ev = 0, m2 = 0;
  for (let i = 0; i < pmf.p.length; i++) { const w = pmf.p[i]; if (w < 1e-12) continue; const v = pay(pmf.lo + i); ev += w * v; m2 += w * v * v; }
  return { ev, vr: Math.max(m2 - ev * ev, 1e-9) };
};
/* tamaño: ¼ de Kelly (f ≈ EV/varianza), en pasos de 0.5u, techo cap (1u = 1 % del bankroll) */
T5.stake = function (ev, vr, cap) {
  if (!(ev > 0) || !(vr > 0)) return 0;
  const f = T5.RISK.KELLY * ev / vr;
  return Math.min(cap || T5.RISK.CAP_U, Math.round(f / T5.RISK.UNIT * 2) / 2);
};
T5.sizeOf = function (c) {
  let u = c.units_calc || 0;
  if (c.cup) u = Math.min(u, 1);
  if (u && c.rot) u = Math.max(0, u - 0.5);
  return u;
};
/* total esperado de un partido (deportes de goles/carreras): equipo si hay ≥8 partidos de cada uno, si no promedio de la liga */
T5.expTotal = function (sp, h, a) {
  const m = T5.TOT[sp]; if (!m) return null;
  const ok = (m.n[h] || 0) >= T5.RISK.MIN_TOT_N && (m.n[a] || 0) >= T5.RISK.MIN_TOT_N;
  return { T: ok ? m.mu + m.t[h] + m.t[a] : m.mu, team: ok };
};
/* El mercado no "cree" que la media sea la línea: con Poisson/Skellam (asimétricas) una línea de 2.5 goles es justa con una media de ~2.7.
   Estas funciones buscan, por bisección, la media que hace justa (50/50, sin margen de la casa) cada línea; el modelo se acerca a ESA media. */
T5.bisect = function (f, lo, hi) { for (let i = 0; i < 40; i++) { const mid = (lo + hi) / 2; if (f(mid) > 0) hi = mid; else lo = mid; } return (lo + hi) / 2; };
T5.fairMargin = function (sp, line, T) {
  const C = T5.CFG[sp], L = T5.lineSplit(line), bound = C.dist === 'normal' ? 4 * C.sd : Math.max(0.5, T - 0.1);
  const pay = s => k => L.reduce((a, l) => a + T5.payoff(s * (k + l), 2, 'push'), 0) / L.length;
  return T5.bisect(M => { const p = T5.pmfMargin(sp, M, T); return T5.evalPmf(p, pay(1)).ev - T5.evalPmf(p, pay(-1)).ev; }, -bound, bound);
};
T5.fairTotal = function (sp, ou, sd) {
  const C = T5.CFG[sp], L = T5.lineSplit(ou);
  const mk = m => (C.tot === 'poisson' ? { lo: 0, p: T5.poisson(m, Math.ceil(m + 8 * Math.sqrt(m) + 10)) } : T5.pmfNormal(m, sd));
  const pay = s => k => L.reduce((a, l) => a + T5.payoff(s * (k - l), 2, 'push'), 0) / L.length;
  return T5.bisect(m => { const p = mk(m); return T5.evalPmf(p, pay(1)).ev - T5.evalPmf(p, pay(-1)).ev; }, Math.max(0.2, ou * 0.3), Math.max(2 * ou, 3));
};
/* hándicap / moneyline: g = partido, a = resultado de analyze() (margin, side, bl, ...) */
T5.evalSpreadGame = function (g, a) {
  const sp = g.sport, C = T5.CFG[sp], R = T5.RISK, mkt = n(g.line), sgn = a.side === 'home' ? 1 : -1;
  let T = null, lgAvg = false;
  if (C.dist === 'skellam') {
    const e = T5.expTotal(sp, g.home, g.away);
    if (!e) return { ok: false, miss: 'histórico de goles/puntos' };
    T = e.T; lgAvg = !e.team;
  }
  const Mm = T5.fairMargin(sp, mkt, T), Ms = Mm + C.lambda * (a.margin - Mm);
  const pmf = T5.pmfMargin(sp, Ms, T);
  let odds, r;
  if (g.est) {
    const imp = g.p ? (a.side === 'home' ? g.p[0] : g.p[1]) / 100 : NaN;
    if (!(imp > 0 && imp < 1)) return { ok: false, miss: 'cuota moneyline' };
    odds = 1 / (imp * (1 + R.ML_MARGIN));                  // cuota estimada: probabilidad del feed + margen típico de la casa
    r = T5.evalPmf(pmf, k => T5.payoff(sgn * k, odds, C.tie));
  } else {
    odds = R.FLAT_ODDS;                                    // cuota estimada a precio par; el feed no trae el precio del hándicap
    const L = T5.lineSplit(a.bl);
    r = T5.evalPmf(pmf, k => L.reduce((s, l) => s + T5.payoff(sgn * (k + l), odds, 'push'), 0) / L.length);
  }
  return { ok: true, ev: r.ev, vr: r.vr, odds, Ms, Mm, lgAvg, pEq: t5clamp((r.ev + 1) / odds, 0.03, 0.97), delta: sgn * (Ms - Mm) / C.sd * 13.5 };
};
/* totales: pt = {pred, sd} del modelo propio de totales; se elige el lado (más/menos) con mayor EV */
T5.evalTotalGame = function (g, pt) {
  const sp = g.sport, C = T5.CFG[sp], R = T5.RISK, ou = n(g.ou), sdT = pt.sd * R.TOT_SD_INFLATE, odds = R.FLAT_ODDS;
  const muM = T5.fairTotal(sp, ou, sdT), mu = muM + C.lambda * (pt.pred - muM);
  let pmf;
  if (C.tot === 'poisson') { const m = Math.max(0.2, mu); pmf = { lo: 0, p: T5.poisson(m, Math.ceil(m + 8 * Math.sqrt(m) + 10)) }; }
  else pmf = T5.pmfNormal(mu, sdT);
  const L = T5.lineSplit(ou);
  const opts = [1, -1].map(sg => ({ sg, r: T5.evalPmf(pmf, k => L.reduce((s, l) => s + T5.payoff(sg * (k - l), odds, 'push'), 0) / L.length) }));
  const best = opts[0].r.ev >= opts[1].r.ev ? opts[0] : opts[1];
  return { ok: true, side: best.sg > 0 ? 'over' : 'under', ev: best.r.ev, vr: best.r.vr, odds, mu, pEq: t5clamp((best.r.ev + 1) / odds, 0.03, 0.97), delta: best.sg * (mu - muM) / pt.sd * 13.5, muM };
};

/* ------------------------------------------------------------------ resultados -> índices y modelo de totales */
T5.build = function (res) {
  const IDX = { NFL: {}, NBA: {}, MLB: {}, SOC: {}, NHL: {} }, ALL = { NFL: [], NBA: [], MLB: [], SOC: [], NHL: [] };
  for (const lg in res) {
    const sp = T5_SPORT(lg);
    if (!res[lg] || typeof res[lg] !== 'object') continue;
    for (const id in res[lg]) {
      if (!Array.isArray(res[lg][id])) continue;            // marcadores internos (_boot)
      const [d, h, a, hs, as_] = res[lg][id];
      if (hs == null || as_ == null) continue;
      const g = { d, h, a, hs, as: as_, lg };
      ALL[sp].push(g);
      (IDX[sp][h] = IDX[sp][h] || []).push(g);
      (IDX[sp][a] = IDX[sp][a] || []).push(g);
    }
  }
  for (const sp in IDX) for (const t in IDX[sp]) IDX[sp][t].sort((x, y) => (x.d < y.d ? 1 : -1));
  T5.IDX = IDX; T5.ALL = ALL;
  T5.TOT = {};
  for (const sp in ALL) T5.TOT[sp] = T5.fitTotals(ALL[sp]);
  T5.loaded = true;
};

/* total esperado = mu + t_local + t_visitante (mínimos cuadrados con regularización, Gauss-Seidel) */
T5.fitTotals = function (games) {
  if (games.length < 20) return null;
  const mu = games.reduce((s, g) => s + g.hs + g.as, 0) / games.length;
  const by = {};
  games.forEach(g => {
    const y = g.hs + g.as;
    (by[g.h] = by[g.h] || []).push({ y, o: g.a });
    (by[g.a] = by[g.a] || []).push({ y, o: g.h });
  });
  const t = {}; Object.keys(by).forEach(k => t[k] = 0);
  const LAM = 4;
  for (let it = 0; it < 80; it++) for (const k in by) {
    let s = 0; by[k].forEach(r => s += r.y - mu - t[r.o]);
    t[k] = s / (by[k].length + LAM);
  }
  let se = 0;
  games.forEach(g => { const e = g.hs + g.as - (mu + t[g.h] + t[g.a]); se += e * e; });
  const n = {}; Object.keys(by).forEach(k => n[k] = by[k].length);
  return { mu, t, n, sd: Math.max(Math.sqrt(se / games.length), 0.5) };
};
T5.predTotal = function (sp, h, a) {
  const m = T5.TOT[sp];
  if (!m || (m.n[h] || 0) < T5.RISK.MIN_TOT_N || (m.n[a] || 0) < T5.RISK.MIN_TOT_N) return null;
  return { pred: m.mu + m.t[h] + m.t[a], sd: m.sd };
};

/* ------------------------------------------------------------------ utilidades de partido */
T5.kick = g => { const [y, m, d] = g.date.split('-').map(Number), [hh, mm] = (g.time || '12:00').split(':').map(Number); return Date.UTC(y, m - 1, d, hh, mm) - (SLATE && SLATE.tz != null ? SLATE.tz : -5) * 3600e3; };
T5.last10 = (sp, team) => (T5.IDX[sp] && T5.IDX[sp][team] || []).slice(0, 10).map(g => {
  const home = g.h === team;
  return { d: g.d, v: home ? 'H' : 'A', opp: home ? g.a : g.h, gf: home ? g.hs : g.as, ga: home ? g.as : g.hs, lg: g.lg };
});
T5.h2h = (sp, h, a) => (T5.IDX[sp] && T5.IDX[sp][h] || []).filter(g => g.h === a || g.a === a).slice(0, 10).map(g => {
  const curHome = g.h === h, gh = curHome ? g.hs : g.as, ga = curHome ? g.as : g.hs;
  return { d: g.d, curHome, gh, ga, w: gh > ga ? 'h' : gh < ga ? 'a' : 'd', txt: g.h + ' ' + g.hs + '-' + g.as + ' ' + g.a };
});
T5.res = r => (r.gf > r.ga ? 'W' : r.gf < r.ga ? 'L' : 'D');
T5.ago = iso => { if (!iso) return 'sin datos'; const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000); return m < 1 ? 'ahora' : m < 60 ? 'hace ' + m + ' min' : m < 1440 ? 'hace ' + Math.round(m / 60) + ' h' : 'hace ' + Math.round(m / 1440) + ' d'; };

/* ------------------------------------------------------------------ confianza 0-100 (determinista: no depende del navegador) */
T5.confidence = function (c) {
  const comp = Math.max(0, 1 - c.missing.length / Math.max(c.required, 1) - (c.soft ? 0.1 : 0));
  let liq = c.nb ? Math.min(c.nb / 8, 1) : (c.est ? 0.15 : 0.25);
  if (c.liqUnv) liq *= 0.6;                         // penalización suave: liquidez no verificada
  const cons = c.consistency == null ? 0.5 : c.consistency;
  const age = SLATE && SLATE.generated ? (Date.now() - new Date(SLATE.generated).getTime()) / 60000 : 999;
  const fresh = age <= 120 ? 1 : Math.max(0, 1 - (age - 120) / 360);
  const ev = c.ev == null ? 0 : c.ev;
  const sanity = ev <= 0.05 ? 1 : ev >= 0.12 ? 0 : 1 - (ev - 0.05) / 0.07;   // edges enormes casi siempre son error de datos
  const parts = { completeness: comp, liquidity: liq, consistency: cons, freshness: fresh, sanity };
  let score = 0; for (const k in parts) score += T5.W[k] * parts[k];
  if (c.rot) score -= 10;                           // riesgo de rotación: penaliza la confianza
  score = Math.round(Math.min(score, T5.CAP_Q) * 10) / 10;   // calidad de datos: nunca 'casi segura'
  return { score, parts, label: score >= 70 ? 'alta' : score >= T5.MIN_CONF ? 'media' : 'baja' };
};

/* ------------------------------------------------------------------ candidatos por partido (hándicap/moneyline + totales) */
T5.reason = function (g, a, m) {
  const p = a.parts, bits = [];
  const side = a.side === 'home' ? g.home : g.away;
  const push = (v, txt) => { if (Math.abs(v) >= 0.05) bits.push([Math.abs(v), txt]); };
  const toSide = v => (a.side === 'home' ? v : -v);
  push(p.ratings, toSide(p.ratings) > 0 ? 'rating favorable a ' + side : 'rating en contra de ' + side);
  push(p.inj, toSide(p.inj) > 0 ? 'lesiones del rival (' + t5f(toSide(p.inj)) + ')' : 'lesiones propias (' + t5f(toSide(p.inj)) + ')');
  push(p.trav, a.km ? 'viaje del visitante ' + Math.round(a.km) + ' km' + (a.tz > 0 ? ', ' + a.tz + ' huso(s) al este' : '') : 'viaje del visitante');
  push(p.rest, 'diferencia de descanso');
  if (p.w > 0) bits.push([p.w * 10, 'clima adverso']);
  bits.sort((x, y) => y[0] - x[0]);
  return (bits.slice(0, 3).map(b => b[1]).join('; ') || 'ventaja del modelo sobre la línea') + '.';
};

T5.cands = function (g) {
  const out = [], sp = g.sport, P = SP[sp], C = T5.CFG[sp];
  const ts = T5.kick(g), roof = (typeof info === 'function' && info(sp, g.home)) ? info(sp, g.home).r : (g.roof || '');
  const needW = P.wx && roof !== 'D' && g.roof !== 'D';
  const injOk = SLATE && SLATE.meta && SLATE.meta.inj_ok ? SLATE.meta.inj_ok[sp] : undefined;
  const rot = !!g.cup && !g.sup && (!g.rd || !/(quarter|semi|final|cuartos)/i.test(g.rd) || /(round of|1st|2nd|3rd|4th|5th|first|second|third|fourth|primera|segunda)/i.test(g.rd));
  const base = { g, cup: !!g.cup, rot, sport: sp, ts, lg: g.lg || 'manual', home: g.home, away: g.away, nb: g.nb || 0, est: !!g.est };
  const common = () => {
    const miss = [];
    if (needW && !(has(g.temp) || has(g.wind))) miss.push('clima');
    if (sp !== 'SOC' && injOk === false) miss.push('lesiones');
    const warns = [];
    if (g.lg === 'laliga2') {                       // Segunda: exigir ≥2 casas cuando se conoce
      if (g.nb && g.nb < 2) miss.push('liquidez (<2 casas)');
      else if (!g.nb) warns.push('liquidez no verificada (Segunda exige ≥2 casas)');
    }
    if (g.cup) warns.push('copa: mercado a 90 min (sin prórroga ni penales); no mezclar con «clasificar»' + (rot ? ' · riesgo de rotación (ronda temprana o desconocida)' : ''));
    if (sp === 'NHL') warns.push('portero titular no verificado (solo se conoce vía lesiones)');
    if (sp === 'MLB') warns.push('lanzador abridor no verificado: confirma el pitcher antes de apostar');
    if (sp === 'SOC') warns.push('alineaciones y lesiones no disponibles en el feed gratuito');
    return { missing: miss, required: 2 + (needW ? 1 : 0) + (sp !== 'SOC' ? 1 : 0), soft: sp === 'SOC' || sp === 'NHL' || sp === 'MLB', warns, liqUnv: g.lg === 'laliga2' && !g.nb };
  };
  const l10h = T5.last10(sp, g.home), l10a = T5.last10(sp, g.away), hh = T5.h2h(sp, g.home, g.away);
  /* --- solo hándicap, con el margen del servidor (totales y moneyline fuera: aún no se registran ni validan) */
  const a0 = analyze(g);
  if (!a0.err && !g.est) {
    const c = Object.assign({}, base, common(), { market: 'spread', mlabel: 'Hándicap' }), a = T5.unify(g, a0);
    const m = a ? T5.evalSpreadGame(g, a) : { ok: false, miss: 'margen del servidor' };
    if (!m.ok) { c.missing.push(m.miss); out.push(Object.assign(c, { tip: '', delta: 0, edge_pct: null, ev: null, units_calc: 0, sources: [], key: 'x' })); return out; }
    if (a.led.tier !== 'oficial') { c.soft = true; c.warns.push('el servidor tiene datos incompletos de este partido'); }
    if (m.lgAvg) c.warns.push('total esperado = promedio de la liga');
    const marks = [], rows = a.side === 'home' ? l10h : l10a;
    if (rows.length >= 5) marks.push(rows.filter(r => T5.res(r) === 'W').length / rows.length >= 0.5 ? 1 : 0);
    if (hh.length >= 2) marks.push(hh.filter(x => x.w === (a.side === 'home' ? 'h' : 'a')).length >= hh.filter(x => x.w === (a.side === 'home' ? 'a' : 'h')).length ? 1 : 0);
    Object.assign(c, {
      tip: a.team + ' ' + fmt(a.spread), side: a.side, a, delta: m.delta, edge_pct: m.ev * 100, ev: m.ev, odds: m.odds, odds_est: true,
      units_calc: T5.stake(m.ev, m.vr, T5.RISK.CAP_U), model_prob: m.pEq, implied_prob: 1 / m.odds,
      consistency: marks.length ? marks.reduce((x, y) => x + y, 0) / marks.length : null,
      reasoning: 'El servidor espera que ' + (a.margin >= 0 ? g.home : g.away) + ' gane por ' + t5r1(Math.abs(a.margin)) + '; la línea de ' + g.home + ' es ' + fmt(n(g.line)) + '.',
      line: g.line, key: [sp, g.date, g.home, g.away, 'spread'].join('|'),
      sources: ['ESPN (calendario y cuotas)', 'Motor del servidor (ratings y ajustes)'].concat(g.nb ? ['The Odds API (' + g.nb + ' casas)'] : [])
    });
    out.push(c);
  }
  return out;
};

/* UN SOLO MOTOR: el margen es el que calcula el servidor y queda en el registro; analyze() solo aporta la línea y el mejor precio */
T5.ledKey = (lg, d, h, a) => [lg, d, h, a].join('|');
T5.unify = function (g, a) {
  const e = T5.LED[T5.ledKey(g.lg, g.date, g.home, g.away)];
  if (!e || e.margin == null || !has(g.line)) return null;
  const mkt = n(g.line), side = e.margin + mkt >= 0 ? 'home' : 'away';
  const bl = side === 'home' ? (has(g.bestH) ? n(g.bestH) : mkt) : (has(g.bestA) ? n(g.bestA) : mkt);
  return Object.assign({}, a, { margin: e.margin, side, bl, team: side === 'home' ? g.home : g.away, spread: side === 'home' ? bl : -bl, led: e, noR: false });
};
T5.loadLedger = async function () {
  const now = new Date(), map = {};
  for (const k of [0, 1]) {
    const d = new Date(now.getFullYear(), now.getMonth() + k, 1), mo = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0');
    try {
      const r = await fetch('data/ledger/' + mo + '.json?' + Date.now(), { cache: 'no-store' });
      if (r.ok) (await r.json()).entries.forEach(e => { map[T5.ledKey(e.league, e.date, e.home, e.away)] = e; });
    } catch (e) { }
  }
  T5.LED = map;
};

/* ------------------------------------------------------------------ selector */
/* Filtros en orden: dato completo → EV>0 → ventana de tiempo → EV ≥ mínimo del deporte → EV ≤ techo (si no, error de datos) → confianza → tamaño ≥ 0.5u.
   No se rellena hasta 5: si hoy hay menos picks válidos, se muestran menos. */
T5.select = function (cands, now, hours, opt) {
  opt = opt || {};
  const ex = { sin_valor: 0, fuera_de_ventana: 0, ev_bajo: 0, edge_sospechoso: 0, datos_incompletos: 0, confianza_baja: 0, tamano_cero: 0 }, inc = {};
  let pool = [];
  cands.forEach(c => {
    if (c.edge_pct == null) { ex.datos_incompletos++; (inc[c.sport] = inc[c.sport] || new Set()).add(c.missing[0] || 'datos'); return; }
    if (!(c.ev > 0)) { ex.sin_valor++; return; }
    if (hours && !(c.ts >= now && c.ts <= now + hours * 3600e3)) { ex.fuera_de_ventana++; return; }
    const sportMin = T5.CFG[c.sport].minEV, minEV = opt.minEV != null ? Math.max(opt.minEV, sportMin) : (T5.F.value ? sportMin : 0.001);
    if (c.ev < minEV) { ex.ev_bajo++; return; }
    if (c.ev > T5.RISK.EV_CAP) { ex.edge_sospechoso++; return; }
    if (c.missing.length) { ex.datos_incompletos++; (inc[c.sport] = inc[c.sport] || new Set()).add(c.missing.join(', ')); return; }
    const cf = T5.confidence(c);
    if (cf.score < T5.MIN_CONF) { ex.confianza_baja++; return; }
    const units = T5.sizeOf(c);
    if (!units) { ex.tamano_cero++; return; }
    pool.push({ c, cf, units });
  });
  const sc = x => x.c.ev * x.cf.score / 100;
  pool.sort((x, y) => sc(y) - sc(x) || y.c.ev - x.c.ev);
  const chosen = [], warn = [];
  const can = c => !chosen.some(p => p.c.key.split('|').slice(0, 4).join() === c.key.split('|').slice(0, 4).join()) &&
    chosen.filter(p => p.c.sport === c.sport).length < 2 && chosen.filter(p => p.c.lg === c.lg).length < 1;
  pool.forEach(x => { if (chosen.length < T5.SIZE && can(x.c)) chosen.push(Object.assign({ flag: null }, x)); });
  chosen.forEach((p, i) => { p.rank = i + 1; });
  if (chosen.length < T5.SIZE) {
    const why = Object.entries(ex).filter(e => e[1]).map(e => e[0].replace(/_/g, ' ') + ': ' + e[1]);
    warn.push('Hoy solo ' + chosen.length + ' pick' + (chosen.length === 1 ? '' : 's') + ' superan los filtros de valor, calidad y diversificación; no se rellena hasta ' + T5.SIZE + (why.length ? ' (descartes → ' + why.join(', ') + ')' : '') + '.');
  }
  if (ex.edge_sospechoso) warn.push(ex.edge_sospechoso + ' candidato(s) con EV > ' + T5.RISK.EV_CAP * 100 + ' % descartados: un edge así casi siempre es un dato erróneo. Revisa líneas, ratings y lesiones.');
  for (const sp in inc) warn.push(sp + ': candidatos excluidos por datos incompletos (' + [...inc[sp]].join('; ') + '). No se inventan valores.');
  return { picks: chosen, warn, n: cands.length, ex, pool };
};

/* ------------------------------------------------------------------ textos de metodología (generados desde la configuración: no pueden quedar obsoletos) */
T5.methodShort = function () {
  const C = T5.CFG, pc = x => Math.round(x * 100);
  return `Modo prueba (modelo sin calibrar). El margen lo calcula el servidor, el mismo que queda en el registro, y se acerca a la línea del mercado (se confía en el modelo un ${pc(C.NFL.lambda)} % en NFL, NBA y MLB y un ${pc(C.SOC.lambda)} % en NHL y fútbol). Solo hándicap, a cuota 1.91 estimada. Se exige EV ≥ ${C.NFL.minEV * 100} % (NFL, NBA) o ${C.MLB.minEV * 100} % (MLB, NHL, fútbol) y ≤ ${T5.RISK.EV_CAP * 100} %. Máximo ${T5.RISK.CAP_U}u. La «calidad de datos» (máx. ${T5.CAP_Q}) mide la información disponible, no la probabilidad de acertar. Es normal que haya días sin picks.`;
};
T5.methodFull = function () {
  return `<b>Modo prueba</b>: el modelo todavía no está calibrado con resultados suficientes. No lo uses para apostar dinero.<br>
<b>Un solo motor</b>: el margen previsto (ratings, ventaja de local, lesiones, viaje, descanso y clima) lo calcula el servidor y es el mismo que se guarda en el <a href="registro.html">registro</a>.<br>
<b>Cómo se decide</b>: ${T5.methodShort().replace('Modo prueba (modelo sin calibrar). ', '')}<br>
<b>Top 5</b>: próximas ${T5.HOURS} h, máx. 2 por deporte y 1 por liga. No se rellena.<br>
<b>Límites</b>: totales y moneyline están fuera hasta que se registren; faltan portero, lanzador, alineaciones y xG.`;
};

T5.aboutHTML = function () {
  return `<button class="sm sec" data-t5="close" style="float:right" aria-label="Cerrar">Cerrar</button>
  <div class="brand"><img src="img/logo-icon.svg" alt="" width="44" height="44"><div><h2 style="margin:0">Wolf<span style="color:var(--ac)">Edge</span></h2><div class="by">El Edge de la manada</div></div></div>
  <p style="font-size:14px">WolfEdge analiza cada partido con power ratings, ajustes situacionales (lesiones, viaje, descanso, clima), probabilidad por deporte y tamaño de apuesta por Kelly fraccional (máximo 1 unidad). Incluye el Top 5 del Día.</p>
  <p style="font-size:14px">Se inspira en el enfoque público de Billy Walters y el Computer Group (ratings propios y ventaja matemática). No tiene relación ni afiliación con ellos.</p>
  <p style="font-size:14px"><b>Creado y desarrollado por Ronny Aragón Ysalgue.</b></p>
  <div class="disc">© 2026 WolfEdge. Herramienta de análisis estadístico: no coloca apuestas ni garantiza ganancias. Apuesta solo lo que puedas permitirte perder.</div>`;
};

/* ------------------------------------------------------------------ render del Top 5 */
T5.compute = function (list) {
  let all = [];
  list.forEach(g => { try { T5.cands(g).forEach(c => all.push(c)); } catch (e) { } });
  const F = T5.F, now = Date.now(), isToday = S.day === today(), hrs = isToday ? T5.HOURS : 0;
  all = all.filter(c => (!F.sport || c.sport === F.sport) && true);
  const r = T5.select(all, now, hrs);
  r.comboRes = { combo: null, n: 0, reason: '' };               // combinada eliminada
  r.picks.forEach(p => { p.cf = T5.confidence(p.c); });
  r.picks = r.picks.filter(p => (!F.units || p.units === +F.units) && (!F.conf || p.cf.label === F.conf));
  return r;
};

T5.MEDAL = ['🥇', '🥈', '🥉', '4', '5'];
T5.card = function (p) {
  const c = p.c, g = c.g, P = SP[c.sport], stake = p.units * T5.RISK.UNIT * n(S.bank), col = { alta: 'var(--ac)', media: 'var(--warn)', baja: 'var(--bad)' }[p.cf.label];
  const rs = c.reasoning.length > 140 ? c.reasoning.slice(0, 137) + '…' : c.reasoning;
  const lg = (Object.values(LG).flat().find(x => x[0] === c.lg) || [])[1] || P.n;
  return `<div class="card pick t5"><div class="row" style="align-items:flex-start">
  <div style="min-width:0"><div class="rank">${T5.MEDAL[p.rank - 1] || p.rank} · ${t5esc(lg)} · ${t5esc(g.date)} ${t5esc(g.time || '')}</div>
  <div class="big">${t5esc(c.tip)}</div><div class="mut">${t5esc(g.away)} @ ${t5esc(g.home)} · ${t5esc(c.mlabel)}</div></div>
  <div style="text-align:right;white-space:nowrap"><div class="big" style="color:var(--ac)">${t5f(c.delta)}</div><div class="mut" style="font-size:11px">Delta</div>
  <div style="font-weight:700">${p.units}u · $${stake.toFixed(0)}</div></div></div>
  <div style="margin:6px 0 2px"><span class="tag g">EV ${t5r1(c.edge_pct)} %</span><span class="tag">Modelo ${(c.model_prob * 100).toFixed(0)} % · necesario ${(c.implied_prob * 100).toFixed(0)} %</span><span class="tag">Cuota ${c.odds.toFixed(2)} (est.)</span>${c.line != null && c.market === 'spread' ? '<span class="tag">Línea local ' + fmt(n(c.line)) + '</span>' : ''}</div>
  <div title="Calidad de datos ${p.cf.score}/100" style="display:flex;align-items:center;gap:8px;margin:6px 0"><div style="height:6px;width:110px;background:var(--line);border-radius:4px;overflow:hidden"><div style="height:100%;width:${p.cf.score}%;background:${col}"></div></div><span class="mut" style="font-size:12px">calidad de datos ${p.cf.label} (${p.cf.score})</span></div>
  <div style="font-size:13px">${t5esc(rs)}</div>
  ${p.flag ? '<div class="warn" style="font-size:12px">⚠ ' + t5esc(p.flag) + '</div>' : ''}
  ${(c.warns || []).length ? '<div class="warn" style="font-size:12px">⚠ ' + c.warns.map(t5esc).join('<br>⚠ ') + '</div>' : ''}
  <div class="mut" style="font-size:11px;margin-top:4px">Fuentes: ${t5esc(c.sources.join(', '))}</div>
  <button class="sm sec" style="margin-top:8px" data-t5="open" data-key="${t5esc(c.key)}">Ver análisis completo</button></div>`;
};

T5.render = function () {
  const box = document.getElementById('picks');
  if (!box) return;
  const list = S.games.filter(g => g.date === S.day).map(g => Object.assign({ time: g.time || g.t }, g));
  T5.curList = list;
  const r = T5.compute(list);
  T5.last = r;
  const F = T5.F, sel = (id, opts, v) => `<select data-t5="f" data-tf="${id}">${opts.map(o => `<option value="${o[0]}"${String(o[0]) === String(v) ? ' selected' : ''}>${o[1]}</option>`).join('')}</select>`;
  let h = `<div class="card"><div class="row" style="flex-wrap:wrap"><div><span id="t5dot" class="dot"></span><span id="t5upd" class="mut" style="font-size:12px"></span></div>
    <span class="tip"><button class="sm sec" data-t5="meth">Ver metodología</button><span class="tipbox" id="t5meth" hidden>${t5esc(T5.methodShort())}</span></span></div>
    <div class="grid" style="margin-top:8px;grid-template-columns:1fr 1fr 1fr">
    <div><label>Deporte</label>${sel('sport', [['', 'Todos'], ['NFL', 'NFL'], ['NBA', 'NBA'], ['MLB', 'MLB'], ['SOC', 'Fútbol'], ['NHL', 'Hockey']], F.sport)}</div>
    <div><label>Unidades</label>${sel('units', [[0, 'Todas'], [0.5, '0.5u'], [1, '1u']], F.units)}</div>
    <div><label>Calidad de datos</label>${sel('conf', [['', 'Todas'], ['alta', 'Alta'], ['media', 'Media'], ['baja', 'Baja']], F.conf)}</div></div>
    <label style="margin-top:8px;display:flex;gap:6px;align-items:center"><input type="checkbox" style="width:auto" data-t5="f" data-tf="value" ${F.value ? 'checked' : ''}> Solo value bets (EV ≥ ${T5.CFG.NFL.minEV * 100}–${T5.CFG.MLB.minEV * 100} % según deporte)</label></div>`;
  h += r.picks.length ? r.picks.map(T5.card).join('') : '<div class="card mut">Ningún pick cumple los filtros de calidad para este día. Pasar también es parte del sistema.</div>';
  if (r.warn.length) h += '<div class="card warn" style="font-size:12px">⚠ ' + r.warn.map(t5esc).join('<br>⚠ ') + '</div>';
  const exp = r.picks.reduce((s, p) => s + p.units * T5.RISK.UNIT * n(S.bank), 0);
  if (r.picks.length) h += `<div class="mut" style="font-size:13px">Exposición del Top 5: $${exp.toFixed(0)} (${(exp / Math.max(1, n(S.bank)) * 100).toFixed(1)} % del bankroll) · ${r.n} oportunidades analizadas</div>`;
  h += T5.histHTML(r);
  h += '<div class="disc" style="margin-top:10px">El Top 5 del Día se genera automáticamente con la fórmula WolfEdge (valor esperado por deporte). No garantiza ganancias. Las cuotas cambian; verifica antes de apostar. Apuesta solo lo que puedas permitirte perder. La app no coloca apuestas: solo analiza y recomienda.</div>';
  box.innerHTML = h;
  try { const set = (i, v) => { const e = document.getElementById(i); if (e) e.textContent = v; }; set('k1', r.n); set('k2', r.picks.length + (r.comboRes && r.comboRes.combo ? 1 : 0)); set('k3', new Set((S.games || []).map(g => g.lg)).size || '–'); } catch (e) {}
  T5.tick();
  if (typeof renderSearch === 'function') renderSearch();
};

/* registro de versiones del Top 5 (solo informativo, local a este navegador; NO interviene en ningún cálculo) */
T5.histHTML = function (r) {
  let H = [];
  try { H = JSON.parse(localStorage.getItem('wt5versions') || '[]'); } catch (e) { }
  const sig = S.day + '|' + (SLATE ? SLATE.generated : '') + '|' + r.picks.map(p => p.c.key + p.units).join(',');
  if (r.picks.length && (!H.length || H[0].sig !== sig)) {
    H.unshift({ sig, at: new Date().toISOString(), day: S.day, gen: SLATE ? SLATE.generated : null, picks: r.picks.map(p => ({ m: p.c.home + ' - ' + p.c.away, t: p.c.tip, d: t5r1(p.c.edge_pct), u: p.units })) });
    H = H.slice(0, 30);
    try { localStorage.setItem('wt5versions', JSON.stringify(H)); } catch (e) { }
  }
  if (!H.length) return '';
  return '<details style="margin-top:8px"><summary class="mut" style="font-size:13px">Registro de versiones del Top 5 (guardado en este navegador, ' + H.length + ')</summary>' +
    H.map(v => `<div class="mut" style="font-size:12px;margin:6px 0"><b>${new Date(v.at).toLocaleString()}</b> · día ${t5esc(v.day)}<br>${v.picks.map((p, i) => (i + 1) + '. ' + t5esc(p.m) + ' — ' + t5esc(p.t) + ' (EV ' + p.d + ' %, ' + p.u + 'u)').join('<br>')}</div>`).join('') + '</details>';
};

T5.tick = function () {
  const u = document.getElementById('t5upd'); if (!u) return;
  const gen = SLATE && SLATE.generated;
  u.textContent = gen ? ' Datos del servidor actualizados ' + T5.ago(gen) + ' (se revisa cada minuto)' : ' Sin conexión con el servidor de datos: usando calendario incluido';
  const d = document.getElementById('t5dot'); if (d) d.className = 'dot' + (gen && (Date.now() - new Date(gen).getTime()) < 3 * 3600e3 ? ' live' : '');
};

/* ------------------------------------------------------------------ detalle de partido (modal) */
T5.openGame = function (g) { T5.modal = g; T5.ov = { h: '', a: '' }; T5.h2hHome = false; T5.drawModal(); };
T5.drawModal = function () {
  let m = document.getElementById('t5modal');
  if (!T5.modal) { if (m) m.remove(); return; }
  if (!m) { m = document.createElement('div'); m.id = 't5modal'; document.body.appendChild(m); }
  m.innerHTML = '<div class="mback" data-t5="close"><div class="mbox" data-t5="stop">' + (T5.modal.about ? T5.aboutHTML() : T5.detailHTML(T5.modal)) + '</div></div>';
};

T5.table = function (sp, team, filt, who) {
  const rows = T5.last10(sp, team), shown = rows.filter(r => !filt || r.v === filt);
  const btn = (v, l) => `<button class="sm sec" style="${filt === v ? 'border-color:var(--ac);color:var(--ac)' : ''}" data-t5="ov" data-w="${who}" data-v="${v}">${l}</button>`;
  let h = `<div><div class="row"><b>${t5esc(team)}</b><span>${btn('', 'Todos')} ${btn('H', 'Local')} ${btn('A', 'Visitante')}</span></div>`;
  if (!shown.length) return h + '<div class="mut" style="font-size:12px">Sin partidos en la temporada cargada.</div></div>';
  h += '<table class="t"><tr><th>Fecha</th><th>L/V</th><th>Rival</th><th>Res.</th><th>xG</th><th>Córn.</th><th>Tarj.</th></tr>';
  shown.forEach(r => { const x = T5.res(r); h += `<tr><td>${new Date(r.d).toLocaleDateString(undefined, { day: '2-digit', month: 'short' })}</td><td>${r.v === 'H' ? 'L' : 'V'}</td><td>${t5esc(r.opp)}</td><td style="color:${x === 'W' ? 'var(--ac)' : x === 'L' ? 'var(--bad)' : 'var(--warn)'}">${x} ${r.gf}-${r.ga}</td><td>—</td><td>—</td><td>—</td></tr>`; });
  return h + '</table></div>';
};

T5.h2hChart = function (g) {
  let rows = T5.h2h(g.sport, g.home, g.away);
  if (T5.h2hHome) rows = rows.filter(r => r.curHome);
  const w = { h: rows.filter(r => r.w === 'h').length, d: rows.filter(r => r.w === 'd').length, a: rows.filter(r => r.w === 'a').length };
  let h = `<div class="row"><b>Cara a cara</b><label style="margin:0;display:flex;gap:6px;align-items:center"><input type="checkbox" style="width:auto" data-t5="h2hf" ${T5.h2hHome ? 'checked' : ''}> Solo con ${t5esc(g.home)} de local</label></div>`;
  if (!rows.length) return h + '<div class="mut" style="font-size:12px">Sin enfrentamientos en la temporada cargada (el histórico gratuito solo cubre la temporada actual).</div>';
  const tot = rows.length, pc = x => Math.round(x / tot * 100);
  h += `<div style="display:flex;height:14px;border-radius:7px;overflow:hidden;margin:6px 0"><div style="width:${pc(w.h)}%;background:var(--ac)"></div><div style="width:${pc(w.d)}%;background:var(--warn)"></div><div style="width:${pc(w.a)}%;background:var(--bad)"></div></div>
  <div class="mut" style="font-size:12px">${t5esc(g.home)} ${pc(w.h)} % (${w.h}) · empates ${pc(w.d)} % (${w.d}) · ${t5esc(g.away)} ${pc(w.a)} % (${w.a}) · últimos ${tot}</div>`;
  const bw = 26, H = 70, mx = Math.max(1, ...rows.map(r => Math.abs(r.gh - r.ga)));
  h += `<svg viewBox="0 0 ${rows.length * bw + 4} ${H}" style="width:100%;max-height:90px;margin-top:6px">${rows.slice().reverse().map((r, i) => {
    const d = r.gh - r.ga, hh = Math.max(3, Math.abs(d) / mx * (H / 2 - 6)), y = d >= 0 ? H / 2 - hh : H / 2;
    return `<rect x="${i * bw + 4}" y="${y}" width="${bw - 6}" height="${hh}" rx="3" fill="${d > 0 ? 'var(--ac)' : d < 0 ? 'var(--bad)' : 'var(--warn)'}"><title>${t5esc(r.txt)}</title></rect>`;
  }).join('')}<line x1="0" x2="${rows.length * bw + 4}" y1="${H / 2}" y2="${H / 2}" stroke="var(--line)"/></svg>
  <div class="mut" style="font-size:11px">Barras = diferencia de goles/puntos desde la óptica de ${t5esc(g.home)} (verde gana, rojo pierde). Fuente: ESPN, resultados de la temporada.</div>`;
  return h;
};

T5.trends = function (g) {
  const src = 'ESPN · resultados de la temporada · datos ' + (SLATE && SLATE.generated ? new Date(SLATE.generated).toLocaleString() : 'locales');
  const out = [];
  [[g.home, 'h'], [g.away, 'a']].forEach(([team, w]) => {
    const rows = T5.last10(g.sport, team), N = rows.length;
    if (N < 5) { out.push(`<li class="mut">${t5esc(team)}: datos insuficientes</li>`); return; }
    const pct = f => Math.round(rows.filter(f).length / N * 100);
    const line = has(g.ou) ? n(g.ou) : (g.sport === 'SOC' ? 2.5 : null);
    const L = [];
    L.push(`${t5esc(team)} ganó ${pct(r => T5.res(r) === 'W')} % de sus últimos ${N}`);
    const hm = rows.filter(r => r.v === 'H'), aw = rows.filter(r => r.v === 'A');
    if (hm.length >= 3) L.push(`En casa: ${Math.round(hm.filter(r => T5.res(r) === 'W').length / hm.length * 100)} % de victorias (${hm.length} partidos)`);
    if (aw.length >= 3) L.push(`De visitante: ${Math.round(aw.filter(r => T5.res(r) === 'W').length / aw.length * 100)} % de victorias (${aw.length} partidos)`);
    if (line != null) L.push(`Más de ${line} en ${pct(r => r.gf + r.ga > line)} % de los últimos ${N}`);
    if (g.sport === 'SOC') { L.push(`Ambos anotan en ${pct(r => r.gf > 0 && r.ga > 0)} % de los últimos ${N}`); L.push(`Portería a cero en ${pct(r => r.ga === 0)} % de los últimos ${N}`); }
    out.push(L.map(x => `<li>${x} <span class="mut">— ${t5esc(src)}</span></li>`).join(''));
  });
  return '<ul style="margin:6px 0 0 16px;padding:0;font-size:13px">' + out.join('') + '</ul>';
};

T5.verdict = function (c) {
  if (c.ev == null) return 'sin datos';
  if (c.ev > T5.RISK.EV_CAP) return 'edge sospechoso: revisa los datos';
  if (c.ev < T5.CFG[c.sport].minEV) return 'sin apuesta (EV bajo)';
  const u = T5.sizeOf(c);
  return u ? u + 'u' : 'sin apuesta (tamaño < 0.5u)';
};

T5.detailHTML = function (g) {
  const cs = T5.cands(g).filter(c => c.edge_pct != null);
  let h = `<div class="row"><b style="font-size:17px">${t5esc(g.away)} @ ${t5esc(g.home)}</b><button class="sm sec" data-t5="close">Cerrar ✕</button></div>
  <div class="mut" style="font-size:12px">${SP[g.sport].n} · ${t5esc(g.date)} ${t5esc(g.time || g.t || '')}${g.est ? ' · moneyline real del mercado (sin hándicap publicado)' : ''}</div>`;
  if (!cs.length) h += '<div class="card mut" style="margin-top:8px">Sin línea/cuotas o sin datos suficientes para calcular el valor de este partido.</div>';
  cs.forEach(c => {
    const cf = T5.confidence(c);
    h += `<div class="card" style="margin-top:8px"><div class="row"><b>${t5esc(c.mlabel)}: ${t5esc(c.tip)}</b><span class="${c.ev > 0 ? 'tag g' : 'tag'}">EV ${t5f(c.edge_pct)} % · ${t5esc(T5.verdict(c))}</span></div>
    <div class="mut" style="font-size:12px">Modelo ${(c.model_prob * 100).toFixed(0)} % · necesario ${(c.implied_prob * 100).toFixed(0)} % (cuota ${c.odds.toFixed(2)} est.) · calidad de datos ${cf.label} (${cf.score}) ${c.missing.length ? '· faltan: ' + t5esc(c.missing.join(', ')) : ''}${(c.warns || []).length ? '<br>⚠ ' + c.warns.map(t5esc).join(' · ') : ''}</div>
    <div style="font-size:13px;margin-top:4px">${c.ev > 0 ? t5esc(c.reasoning) : 'Sin ventaja: no apostar.'}</div></div>`;
  });
  h += '<h3 style="margin:14px 0 4px;font-size:15px">Team Overview — últimos 10</h3><div class="two">' + T5.table(g.sport, g.home, T5.ov.h, 'h') + T5.table(g.sport, g.away, T5.ov.a, 'a') + '</div>' +
    '<div class="mut" style="font-size:11px;margin-top:4px">xG, córners y tarjetas no vienen en el feed gratuito (ESPN); se muestran como "—" en vez de inventarlos. Requieren un proveedor como API-Football.</div>';
  h += '<div class="card" style="margin-top:10px">' + T5.h2hChart(g) + '</div>';
  h += '<h3 style="margin:14px 0 0;font-size:15px">Tendencias</h3>' + T5.trends(g);
  h += '<div class="disc">Las tendencias se calculan sobre los resultados de la temporada cargados por el servidor. La app no coloca apuestas: solo analiza y recomienda.</div>';
  return h;
};

/* ------------------------------------------------------------------ integración con la página principal */
/* analyze() (index.html) calcula margen, ajustes y lado. Esta capa sustituye SOLO su probabilidad y sus unidades por las del
   motor v2, para que la tabla de partidos y el Top 5 muestren lo mismo. Si algo falla, se deja el resultado original. */
T5.patchAnalyze = function () {
  if (T5._patched || typeof window === 'undefined' || typeof window.analyze !== 'function') return false;
  const orig = window.analyze;
  window.analyze = function (g) {
    const a = orig.apply(this, arguments);
    try {
      if (a && !a.err && g && T5.CFG[g.sport]) {
        const u = g.est ? null : T5.unify(g, a), m = u ? T5.evalSpreadGame(g, u) : null;
        if (m && m.ok) { a.margin = u.margin; a.side = u.side; a.team = u.team; a.spread = u.spread; a.prob = m.pEq; a.ev = m.ev; a.units = m.ev >= T5.CFG[g.sport].minEV && m.ev <= T5.RISK.EV_CAP ? T5.stake(m.ev, m.vr, T5.RISK.CAP_U) : 0; }
        else a.units = 0;
      }
    } catch (e) { }
    return a;
  };
  T5._patched = true;
  return true;
};
/* textos de index.html que dependen de la fórmula: se generan desde T5.CFG para que no se desactualicen */
T5.syncCopy = function () {
  try {
    const h = [...document.querySelectorAll('h2')].find(x => /^Cómo decide/i.test(x.textContent.trim()));
    const card = h && h.nextElementSibling;
    if (card) card.innerHTML = T5.methodFull();
    document.querySelectorAll('.we-feat b').forEach(b => { if (b.textContent.trim() === 'Modelo IA') b.textContent = 'Modelo estadístico'; });
  } catch (e) { }
};
/* La función de carga de index.html escribe en #upd; si no existe se interrumpe y no pinta los partidos del día */
T5.ensureUpd = function () {
  if (typeof document === 'undefined' || !document.body || document.getElementById('upd')) return;
  const e = document.createElement('span'); e.id = 'upd'; e.hidden = true; document.body.appendChild(e);
};
T5.boot = async function () {
  T5.ensureUpd(); T5.patchAnalyze(); T5.syncCopy();
  const st = document.createElement('style'); st.textContent = '#we-combo{display:none!important}'; document.head.appendChild(st);
  try { S.day = today(); save(); } catch (e) { }          // abrir siempre en el día de hoy
  await T5.loadLedger();
  try { if (typeof loadSlate === 'function') await loadSlate(); renderAll(); } catch (e) { }
};

/* ------------------------------------------------------------------ eventos y arranque */
T5.loadResults = async function () {
  try {
    const r = await fetch('data/results.json?' + Date.now(), { cache: 'no-store' });
    if (!r.ok) return;
    T5.build(await r.json());
    await T5.loadLedger();
    if (typeof renderPicks === 'function') renderPicks();
  } catch (e) { }
};
if (typeof document !== 'undefined' && document.addEventListener) {
  T5.ensureUpd();
  document.addEventListener('click', ev => {
    const el = ev.target.closest('[data-t5],[data-act="detail"]'); if (!el) return;
    const a = el.dataset.t5 || 'detail';
    if (a === 'stop') return;
    if (a === 'close') { if (el.classList.contains('mback') && ev.target !== el) return; T5.modal = null; T5.drawModal(); return; }
    if (a === 'about') { T5.modal = { about: true }; T5.drawModal(); return; }
    if (a === 'meth') { const b = document.getElementById('t5meth'); if (b) b.hidden = !b.hidden; return; }
    if (a === 'ov') { T5.ov[el.dataset.w] = el.dataset.v; T5.drawModal(); return; }
    if (a === 'open') {
      const c = T5.last && T5.last.picks.map(p => p.c).find(c => c.key === el.dataset.key);
      if (c) T5.openGame(Object.assign({}, c.g)); return;
    }
    if (a === 'detail') {
      const m = SCHED[+el.dataset.k]; if (!m) return;
      const g = schedGame(m); g.time = m.t; T5.openGame(g);
    }
  });
  document.addEventListener('change', ev => {
    const el = ev.target.closest('[data-t5]'); if (!el) return;
    if (el.dataset.t5 === 'f') {
      const f = el.dataset.tf; T5.F[f] = el.type === 'checkbox' ? el.checked : (f === 'units' ? +el.value : el.value); T5.render();
    } else if (el.dataset.t5 === 'h2hf') { T5.h2hHome = el.checked; T5.drawModal(); }
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && T5.modal) { T5.modal = null; T5.drawModal(); } });
  document.addEventListener('click', ev => { if (ev.target.closest && ev.target.closest('#aboutBtn')) { T5.modal = { about: true }; T5.drawModal(); } });
  document.addEventListener('DOMContentLoaded', () => T5.boot());
  window.addEventListener('load', () => { T5.loadResults(); setInterval(T5.loadResults, 600000); setInterval(T5.tick, 30000); });
}
if (typeof module !== 'undefined' && module.exports) module.exports = T5;
