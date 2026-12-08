/* Walters Edge — Top 5 del Día, detalle de partido (últimos 10, H2H, tendencias) y confianza.
   Se carga ANTES del script principal (solo declara funciones); usa S, SP, SLATE, analyze(), phi(), TEAMS... en tiempo de ejecución.
   COMPLIANCE: esta página NO coloca apuestas; solo analiza y recomienda. Respeta los Términos de cada fuente de datos. */
'use strict';
const T5 = {
  IDX: {}, ALL: {}, TOT: {}, loaded: false,
  F: { sport: '', market: '', units: 0, conf: '', value: true },
  ov: { h: '', a: '' }, h2hHome: false, modal: null, last: null,
  W: { completeness: 30, stability: 25, liquidity: 20, consistency: 15, freshness: 10 },
  MIN_EDGE: 3, MIN_CONF: 50, HOURS: 36, SIZE: 5
};
const t5esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const t5r1 = x => Math.round(x * 10) / 10;
const t5f = x => (x > 0 ? '+' : '') + t5r1(x);
const T5_SPORT = lg => ({ nfl: 'NFL', nba: 'NBA', mlb: 'MLB' }[lg] || 'SOC');

/* ------------------------------------------------------------------ resultados -> índices y modelo de totales */
T5.build = function (res) {
  const IDX = { NFL: {}, NBA: {}, MLB: {}, SOC: {} }, ALL = { NFL: [], NBA: [], MLB: [], SOC: [] };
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
  if (!m || (m.n[h] || 0) < 8 || (m.n[a] || 0) < 8) return null;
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

/* ------------------------------------------------------------------ estabilidad del delta (últimas 3 observaciones en este navegador) */
T5.hist = function (key, v) {
  let H = {};
  try { H = JSON.parse(localStorage.getItem('wt5dh') || '{}'); } catch (e) { }
  const gen = SLATE ? SLATE.generated : 'local', arr = H[key] || [];
  if (!arr.length || arr[arr.length - 1].g !== gen) arr.push({ g: gen, v });
  else arr[arr.length - 1].v = v;
  H[key] = arr.slice(-3);
  T5._H = H;
  return H[key].map(x => x.v);
};
T5.saveHist = function () {
  if (!T5._H) return;
  const keys = Object.keys(T5._H);
  if (keys.length > 400) keys.slice(0, keys.length - 400).forEach(k => delete T5._H[k]);
  try { localStorage.setItem('wt5dh', JSON.stringify(T5._H)); } catch (e) { }
};

/* ------------------------------------------------------------------ confianza 0-100 */
T5.confidence = function (c) {
  const comp = Math.max(0, 1 - c.missing.length / Math.max(c.required, 1) - (c.soft ? 0.1 : 0));
  const h = c.hist.slice(-3), pos = h.filter(v => v > 0).length;
  const stab = (pos + (3 - h.length) * 0.5) / 3;
  const liq = c.nb ? Math.min(c.nb / 8, 1) : (c.est ? 0.15 : 0.25);
  const cons = c.consistency == null ? 0.5 : c.consistency;
  const age = SLATE && SLATE.generated ? (Date.now() - new Date(SLATE.generated).getTime()) / 60000 : 999;
  const fresh = age <= 120 ? 1 : Math.max(0, 1 - (age - 120) / 360);
  const parts = { completeness: comp, stability: stab, liquidity: liq, consistency: cons, freshness: fresh };
  let score = 0; for (const k in parts) score += T5.W[k] * parts[k];
  score = Math.round(score * 10) / 10;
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
  const out = [], sp = g.sport, P = SP[sp];
  const ts = T5.kick(g), roof = (typeof info === 'function' && info(sp, g.home)) ? info(sp, g.home).r : (g.roof || '');
  const needW = P.wx && roof !== 'D' && g.roof !== 'D';
  const injOk = SLATE && SLATE.meta && SLATE.meta.inj_ok ? SLATE.meta.inj_ok[sp] : undefined;
  const base = { g, sport: sp, ts, lg: g.lg || 'manual', home: g.home, away: g.away, nb: g.nb || 0, est: !!g.est };
  const common = () => {
    const miss = [];
    if (needW && !(has(g.temp) || has(g.wind))) miss.push('clima');
    if (sp !== 'SOC' && injOk === false) miss.push('lesiones');
    return { missing: miss, required: 2 + (needW ? 1 : 0) + (sp !== 'SOC' ? 1 : 0), soft: sp === 'SOC' };
  };
  const l10h = T5.last10(sp, g.home), l10a = T5.last10(sp, g.away), hh = T5.h2h(sp, g.home, g.away);
  /* --- hándicap / moneyline */
  const a = analyze(g);
  if (!a.err) {
    const c = Object.assign({}, base, common());
    if (a.noR) c.missing.push('ratings');
    const isML = !!g.est, sideTeam = a.team;
    const z = a.eff / P.sd, edge = (a.prob - 0.5) * 100;
    let imp = 0.5;
    if (isML && g.p) imp = (a.side === 'home' ? g.p[0] : g.p[1]) / 100;
    const marks = [], rows = a.side === 'home' ? l10h : l10a;
    if (rows.length >= 5) marks.push(rows.filter(r => T5.res(r) === 'W').length / rows.length >= 0.5 ? 1 : 0);
    if (hh.length >= 2) marks.push(hh.filter(x => x.w === (a.side === 'home' ? 'h' : 'a')).length >= hh.filter(x => x.w === (a.side === 'home' ? 'a' : 'h')).length ? 1 : 0);
    Object.assign(c, {
      market: isML ? 'ml' : 'spread', mlabel: isML ? 'Moneyline' : 'Hándicap',
      tip: isML ? 'Gana ' + sideTeam + ' (moneyline)' : sideTeam + ' ' + fmt(a.spread),
      side: a.side, a, delta: z * 13.5, edge_pct: edge, units_native: a.units,
      model_prob: Math.min(0.97, Math.max(0.03, imp + (isML ? edge / 100 : a.prob - 0.5))), implied_prob: imp,
      consistency: marks.length ? marks.reduce((x, y) => x + y, 0) / marks.length : null,
      reasoning: T5.reason(g, a), line: g.line, key: [sp, g.date, g.home, g.away, isML ? 'ml' : 'spread'].join('|'),
      sources: ['ESPN (calendario y cuotas)', 'Ratings propios (resultados de la temporada)']
        .concat(a.parts.inj ? ['ESPN (lesiones)'] : []).concat(has(g.temp) ? ['Open-Meteo (clima)'] : []).concat(g.nb ? ['The Odds API (' + g.nb + ' casas)'] : [])
    });
    c.missing = c.missing.slice(); c.hist = T5.hist(c.key, c.delta);
    out.push(c);
  }
  /* --- totales (si el feed trae la línea y hay histórico suficiente de ambos equipos) */
  if (has(g.ou)) {
    const pt = T5.predTotal(sp, g.home, g.away);
    const c = Object.assign({}, base, common());
    c.required += 1;
    if (!pt) c.missing.push('histórico de goles/puntos');
    if (pt) {
      const diff = pt.pred - n(g.ou), side = diff > 0 ? 'over' : 'under', z = Math.abs(diff) / pt.sd, edge = (phi(z) - 0.5) * 100;
      const all = l10h.concat(l10a), over = all.length ? all.filter(r => (r.gf + r.ga) > n(g.ou)).length / all.length : null;
      const unit = SP[sp].u;
      Object.assign(c, {
        market: 'totals', mlabel: 'Totales', tip: (side === 'over' ? 'Más de ' : 'Menos de ') + g.ou + ' ' + unit, side,
        delta: z * 13.5, edge_pct: edge, model_prob: phi(z), implied_prob: 0.5,
        consistency: over == null || all.length < 10 ? null : ((over >= 0.5) === (side === 'over') ? 1 : 0),
        reasoning: 'Total esperado ' + t5r1(pt.pred) + ' ' + unit + ' (media ' + t5r1(T5.TOT[sp].mu) + ') frente a la línea ' + g.ou + '. Delta ' + t5f(z * 13.5) + '.',
        key: [sp, g.date, g.home, g.away, 'totals'].join('|'), line: g.ou, pt,
        sources: ['ESPN (calendario y línea de totales)', 'Modelo de totales propio (resultados de la temporada)'].concat(has(g.temp) ? ['Open-Meteo (clima)'] : [])
      });
      c.hist = T5.hist(c.key, c.delta);
      out.push(c);
    } else { c.market = 'totals'; c.delta = 0; out.push(Object.assign(c, { mlabel: 'Totales', tip: '', edge_pct: null, hist: [], reasoning: '', sources: [], key: 'x' })); }
  }
  return out;
};

/* ------------------------------------------------------------------ selector (mismos 6 pasos que el backend) */
T5.unitsFor = d => (d >= 5 ? 3 : d >= 3 ? 2 : 1);
T5.select = function (cands, now, hours) {
  const ex = { 'delta<=0': 0, fuera_de_ventana: 0, 'edge<3%': 0, datos_incompletos: 0, confianza_baja: 0 }, inc = {};
  const minEdge = T5.F.value ? T5.MIN_EDGE : 0.1;
  let pool = [];
  cands.forEach(c => {
    if (c.edge_pct == null) { ex.datos_incompletos++; (inc[c.sport] = inc[c.sport] || new Set()).add(c.missing[0] || 'datos'); return; }
    if (c.delta <= 0) { ex['delta<=0']++; return; }
    if (hours && !(c.ts >= now && c.ts <= now + hours * 3600e3)) { ex.fuera_de_ventana++; return; }
    if (c.edge_pct < minEdge) { ex['edge<3%']++; return; }
    if (c.missing.length) { ex.datos_incompletos++; (inc[c.sport] = inc[c.sport] || new Set()).add(c.missing.join(', ')); return; }
    const cf = T5.confidence(c);
    if (cf.score < T5.MIN_CONF) { ex.confianza_baja++; return; }
    pool.push({ c, cf });
  });
  const sc = x => x.c.delta * x.cf.score / 100;
  pool.sort((x, y) => sc(y) - sc(x) || y.c.edge_pct - x.c.edge_pct);
  const main = pool.filter(x => x.c.delta >= 1.5), filler = pool.filter(x => x.c.delta < 1.5), chosen = [], warn = [];
  const can = (c, cap) => !chosen.some(p => p.c.key.split('|').slice(0, 4).join() === c.key.split('|').slice(0, 4).join()) &&
    chosen.filter(p => p.c.sport === c.sport).length < cap && chosen.filter(p => p.c.lg === c.lg).length < 1 &&
    chosen.filter(p => p.c.market === c.market).length < 2;
  main.forEach(x => { if (chosen.length < T5.SIZE && can(x.c, 2)) chosen.push(Object.assign({ flag: null }, x)); });
  main.concat(filler).forEach(x => {
    if (chosen.length >= T5.SIZE || chosen.includes(x) || chosen.some(p => p.c === x.c)) return;
    if (x.c.delta >= 1.5 && can(x.c, 3)) chosen.push(Object.assign({ flag: 'tercer pick del mismo deporte (única forma de completar 5)' }, x));
  });
  filler.forEach(x => { if (chosen.length < T5.SIZE && !chosen.some(p => p.c === x.c) && can(x.c, 3)) chosen.push(Object.assign({ flag: '1u baja confianza' }, x)); });
  chosen.sort((x, y) => sc(y) - sc(x) || y.c.edge_pct - x.c.edge_pct);
  chosen.forEach((p, i) => { p.rank = i + 1; p.units = p.c.delta >= 1.5 ? T5.unitsFor(p.c.delta) : 1; if (p.flag) warn.push('#' + p.rank + ' ' + p.c.home + '-' + p.c.away + ': ' + p.flag); });
  if (chosen.length < T5.SIZE) {
    const why = Object.entries(ex).filter(e => e[1]).map(e => e[0] + ': ' + e[1]);
    warn.push('Solo ' + chosen.length + ' de ' + T5.SIZE + ' picks cumplen los filtros de calidad y diversificación' + (why.length ? ' (descartes → ' + why.join(', ') + ')' : '') + '.');
  }
  for (const sp in inc) warn.push(sp + ': candidatos excluidos por datos incompletos (' + [...inc[sp]].join('; ') + '). No se inventan valores.');
  return { picks: chosen, warn, n: cands.length, ex };
};

/* ------------------------------------------------------------------ render del Top 5 */
T5.compute = function (list) {
  let all = [];
  list.forEach(g => { try { T5.cands(g).forEach(c => all.push(c)); } catch (e) { } });
  T5.saveHist();
  const F = T5.F;
  const now = Date.now(), isToday = S.day === today();
  all = all.filter(c => (!F.sport || c.sport === F.sport) && (!F.market || c.market === F.market));
  const r = T5.select(all, now, isToday ? T5.HOURS : 0);
  if (!isToday) r.picks = r.picks.filter(p => true);
  r.picks.forEach(p => { p.cf = T5.confidence(p.c); });
  r.picks = r.picks.filter(p => (!F.units || p.units === F.units) && (!F.conf || p.cf.label === F.conf));
  return r;
};

T5.MEDAL = ['🥇', '🥈', '🥉', '4', '5'];
T5.card = function (p) {
  const c = p.c, g = c.g, P = SP[c.sport], stake = p.units * 0.01 * n(S.bank), col = { alta: 'var(--ac)', media: 'var(--warn)', baja: 'var(--bad)' }[p.cf.label];
  const rs = c.reasoning.length > 140 ? c.reasoning.slice(0, 137) + '…' : c.reasoning;
  const lg = (Object.values(LG).flat().find(x => x[0] === c.lg) || [])[1] || P.n;
  return `<div class="card pick t5"><div class="row" style="align-items:flex-start">
  <div style="min-width:0"><div class="rank">${T5.MEDAL[p.rank - 1] || p.rank} · ${t5esc(lg)} · ${g.date} ${g.time || ''}</div>
  <div class="big">${t5esc(c.tip)}</div><div class="mut">${t5esc(g.away)} @ ${t5esc(g.home)} · ${t5esc(c.mlabel)}</div></div>
  <div style="text-align:right;white-space:nowrap"><div class="big" style="color:var(--ac)">${t5f(c.delta)}</div><div class="mut" style="font-size:11px">Delta</div>
  <div style="font-weight:700">${p.units}u · $${stake.toFixed(0)}</div></div></div>
  <div style="margin:6px 0 2px"><span class="tag g">Edge ${t5r1(c.edge_pct)} %</span><span class="tag">Modelo ${(c.model_prob * 100).toFixed(0)} % vs mercado ${(c.implied_prob * 100).toFixed(0)} %</span>${c.line != null && c.market === 'spread' ? '<span class="tag">Línea ' + fmt(n(c.line)) + '</span>' : ''}</div>
  <div title="Confianza ${p.cf.score}/100" style="display:flex;align-items:center;gap:8px;margin:6px 0"><div style="height:6px;width:110px;background:var(--line);border-radius:4px;overflow:hidden"><div style="height:100%;width:${p.cf.score}%;background:${col}"></div></div><span class="mut" style="font-size:12px">confianza ${p.cf.label} (${p.cf.score})</span></div>
  <div style="font-size:13px">${t5esc(rs)}</div>
  ${p.flag ? '<div class="warn" style="font-size:12px">⚠ ' + t5esc(p.flag) + '</div>' : ''}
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
    <span class="tip"><button class="sm sec" data-t5="meth">Ver metodología</button><span class="tipbox" id="t5meth" hidden>Se eligen los partidos con Delta &gt; 0 y edge ≥ 3 %, se puntúa la confianza (datos completos, estabilidad del Delta, liquidez, coherencia con H2H y frescura) y se diversifica por deporte, liga y mercado. Orden: Delta × confianza. Unidades: Delta ≥ 5 → 3u, ≥ 3 → 2u, ≥ 1.5 → 1u.</span></span></div>
    <div class="grid" style="margin-top:8px;grid-template-columns:1fr 1fr 1fr 1fr">
    <div><label>Deporte</label>${sel('sport', [['', 'Todos'], ['NFL', 'NFL'], ['NBA', 'NBA'], ['MLB', 'MLB'], ['SOC', 'Fútbol']], F.sport)}</div>
    <div><label>Mercado</label>${sel('market', [['', 'Todos'], ['spread', 'Hándicap'], ['ml', 'Moneyline'], ['totals', 'Totales']], F.market)}</div>
    <div><label>Unidades</label>${sel('units', [[0, 'Todas'], [1, '1u'], [2, '2u'], [3, '3u']], F.units)}</div>
    <div><label>Confianza</label>${sel('conf', [['', 'Todas'], ['alta', 'Alta'], ['media', 'Media'], ['baja', 'Baja']], F.conf)}</div></div>
    <label style="margin-top:8px;display:flex;gap:6px;align-items:center"><input type="checkbox" style="width:auto" data-t5="f" data-tf="value" ${F.value ? 'checked' : ''}> Solo value bets (edge ≥ 3 %)</label></div>`;
  h += r.picks.length ? r.picks.map(T5.card).join('') : '<div class="card mut">Ningún pick cumple los filtros de calidad para este día. Pasar también es parte del sistema.</div>';
  if (r.warn.length) h += '<div class="card warn" style="font-size:12px">⚠ ' + r.warn.map(t5esc).join('<br>⚠ ') + '</div>';
  const exp = r.picks.reduce((s, p) => s + p.units * 0.01 * n(S.bank), 0);
  if (r.picks.length) h += `<div class="mut" style="font-size:13px">Exposición del Top 5: $${exp.toFixed(0)} (${(exp / Math.max(1, n(S.bank)) * 100).toFixed(1)} % del bankroll) · ${r.n} oportunidades analizadas</div>`;
  h += T5.histHTML(r);
  h += '<div class="disc" style="margin-top:10px">El Top 5 del Día se genera automáticamente con la fórmula Walters (Delta + Game Factors). No garantiza ganancias. Las cuotas cambian; verifica antes de apostar. Apuesta solo lo que puedas permitirte perder. La app no coloca apuestas: solo analiza y recomienda.</div>';
  box.innerHTML = h;
  T5.tick();
  if (typeof renderSearch === 'function') renderSearch();
};

/* historial de versiones (local a este navegador) */
T5.histHTML = function (r) {
  let H = [];
  try { H = JSON.parse(localStorage.getItem('wt5versions') || '[]'); } catch (e) { }
  const sig = S.day + '|' + (SLATE ? SLATE.generated : '') + '|' + r.picks.map(p => p.c.key + p.units).join(',');
  if (r.picks.length && (!H.length || H[0].sig !== sig)) {
    H.unshift({ sig, at: new Date().toISOString(), day: S.day, gen: SLATE ? SLATE.generated : null, picks: r.picks.map(p => ({ m: p.c.home + ' - ' + p.c.away, t: p.c.tip, d: t5r1(p.c.delta), u: p.units })) });
    H = H.slice(0, 30);
    try { localStorage.setItem('wt5versions', JSON.stringify(H)); } catch (e) { }
  }
  if (!H.length) return '';
  return '<details style="margin-top:8px"><summary class="mut" style="font-size:13px">Historial de versiones del Top 5 (guardado en este navegador, ' + H.length + ')</summary>' +
    H.map(v => `<div class="mut" style="font-size:12px;margin:6px 0"><b>${new Date(v.at).toLocaleString()}</b> · día ${v.day}<br>${v.picks.map((p, i) => (i + 1) + '. ' + t5esc(p.m) + ' — ' + t5esc(p.t) + ' (Δ ' + p.d + ', ' + p.u + 'u)').join('<br>')}</div>`).join('') + '</details>';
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
  m.innerHTML = '<div class="mback" data-t5="close"><div class="mbox" data-t5="stop">' + T5.detailHTML(T5.modal) + '</div></div>';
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

T5.detailHTML = function (g) {
  const cs = T5.cands(g).filter(c => c.edge_pct != null);
  T5.saveHist();
  let h = `<div class="row"><b style="font-size:17px">${t5esc(g.away)} @ ${t5esc(g.home)}</b><button class="sm sec" data-t5="close">Cerrar ✕</button></div>
  <div class="mut" style="font-size:12px">${SP[g.sport].n} · ${g.date} ${g.time || g.t || ''}${g.est ? ' · línea estimada desde probabilidades' : ''}</div>`;
  if (!cs.length) h += '<div class="card mut" style="margin-top:8px">Sin línea/cuotas o sin rating propio para calcular el Delta de este partido.</div>';
  cs.forEach(c => {
    const cf = T5.confidence(c);
    h += `<div class="card" style="margin-top:8px"><div class="row"><b>${t5esc(c.mlabel)}: ${t5esc(c.tip)}</b><span class="${c.delta > 0 ? 'tag g' : 'tag'}">Delta ${t5f(c.delta)}${c.delta > 0 ? ' · ' + (c.delta >= 1.5 ? T5.unitsFor(c.delta) : 0) + 'u' : ''}</span></div>
    <div class="mut" style="font-size:12px">Edge ${t5r1(c.edge_pct)} % · confianza ${cf.label} (${cf.score}) ${c.missing.length ? '· faltan: ' + t5esc(c.missing.join(', ')) : ''}</div>
    <div style="font-size:13px;margin-top:4px">${c.delta > 0 ? t5esc(c.reasoning) : 'Sin ventaja: no apostar.'}</div></div>`;
  });
  h += '<h3 style="margin:14px 0 4px;font-size:15px">Team Overview — últimos 10</h3><div class="two">' + T5.table(g.sport, g.home, T5.ov.h, 'h') + T5.table(g.sport, g.away, T5.ov.a, 'a') + '</div>' +
    '<div class="mut" style="font-size:11px;margin-top:4px">xG, córners y tarjetas no vienen en el feed gratuito (ESPN); se muestran como "—" en vez de inventarlos. Requieren un proveedor como API-Football.</div>';
  h += '<div class="card" style="margin-top:10px">' + T5.h2hChart(g) + '</div>';
  h += '<h3 style="margin:14px 0 0;font-size:15px">Tendencias</h3>' + T5.trends(g);
  h += '<div class="disc">Las tendencias se calculan sobre los resultados de la temporada cargados por el servidor. La app no coloca apuestas: solo analiza y recomienda.</div>';
  return h;
};

/* ------------------------------------------------------------------ eventos y arranque */
document.addEventListener('click', ev => {
  const el = ev.target.closest('[data-t5],[data-act="detail"]'); if (!el) return;
  const a = el.dataset.t5 || 'detail';
  if (a === 'stop') return;
  if (a === 'close') { if (el.classList.contains('mback') && ev.target !== el) return; T5.modal = null; T5.drawModal(); return; }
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

T5.loadResults = async function () {
  try {
    const r = await fetch('data/results.json?' + Date.now(), { cache: 'no-store' });
    if (!r.ok) return;
    T5.build(await r.json());
    if (typeof renderPicks === 'function') renderPicks();
  } catch (e) { }
};
if (typeof window !== 'undefined' && typeof document !== 'undefined' && document.addEventListener) {
  window.addEventListener('load', () => { T5.loadResults(); setInterval(T5.loadResults, 600000); setInterval(T5.tick, 30000); });
}
