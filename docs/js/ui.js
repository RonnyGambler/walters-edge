/* WolfEdge UI: pinta Partido destacado, Top 5 y Combinada con los datos reales del motor (T5). */
(function () {
  'use strict';
  if (typeof T5 === 'undefined' || !T5.render) return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = id => document.getElementById(id);
  const SPN = { NFL: ['🏈', 'NFL'], NBA: ['🏀', 'NBA'], MLB: ['⚾', 'MLB'], NHL: ['🏒', 'NHL'], SOC: ['⚽', 'Fútbol'] };
  const ini = t => { const w = String(t || '?').replace(/[^A-Za-zÀ-ÿ0-9 ]/g, '').trim().split(/\s+/); return (w.length > 1 ? w[0][0] + w[1][0] : (w[0] || '?').slice(0, 3)).toUpperCase(); };
  const hue = t => { let h = 0; for (const ch of String(t)) h = (h * 31 + ch.charCodeAt(0)) % 360; return h; };
  const crest = t => `<div class="we-crest" aria-hidden="true" style="background:radial-gradient(circle at 30% 25%,#ffffff55,hsl(${hue(t)} 55% 28%) 62%)">${esc(ini(t))}</div>`;
  const oddsOf = c => (c.implied_prob > 0 && c.implied_prob < 1) ? (1 / c.implied_prob) : null;
  const unitsTxt = u => (u == null ? '–' : u + 'u');

  function spot(p) {
    if (!p) return '<div class="we-empty">Aún no hay un pick con la confianza suficiente. Pasar también es parte del sistema.</div>';
    const c = p.c, g = c.g || {}, sp = SPN[c.sport] || ['', c.sport || ''];
    return `<article class="we-spot"><h3>Máxima confianza del sistema</h3>
      <p class="we-league">${sp[0]} ${esc(sp[1])} · ${esc(g.date || '')}</p>
      <div class="we-vs"><div class="we-team">${crest(c.away)}${esc(c.away)}</div>
        <div class="we-mid"><span class="vs-t">@</span><time>${esc(g.time || g.t || '')}</time><small>${esc(c.mlabel || '')}</small></div>
        <div class="we-team">${crest(c.home)}${esc(c.home)}</div></div>
      <div class="we-chips"><span class="we-chip g">${esc(c.tip)}</span><span class="we-chip g">Edge +${(Math.round(c.edge_pct * 10) / 10)} %</span><span class="we-chip">Confianza ${p.cf.score}/100</span><span class="we-chip">${unitsTxt(p.units)}</span></div>
      <button class="we-btn we-red" data-t5="open" data-key="${esc(c.key)}">Ver análisis</button></article>`;
  }

  function card(p, i) {
    const c = p.c, g = c.g || {}, sp = SPN[c.sport] || ['', c.sport || ''], o = oddsOf(c);
    return `<article class="we-card" data-t5="open" data-key="${esc(c.key)}" tabindex="0" style="cursor:pointer">
      <span class="we-rank">0${i + 1}</span><div class="we-sport">${sp[0]} ${esc(sp[1])}</div>
      <h4>${esc(c.away)} @ ${esc(c.home)}</h4><div class="we-mkt">${esc(c.tip)} · ${esc(c.mlabel || '')}</div>
      <div class="we-row"><div class="we-odds"><small>Cuota justa</small><b>${o ? o.toFixed(2) : '–'}</b></div>
      <div class="we-units"><small>Unidades</small><b>${unitsTxt(p.units)}</b></div></div></article>`;
  }

  function combo(r) {
    const R = r && r.comboRes;
    if (!R || !R.combo) return `<div class="we-empty">${esc(R ? R.reason : 'Sin datos.')}<br><small>Ninguna combinada es segura.</small></div>`;
    const c = R.combo;
    return `<article class="we-combo"><header><h3>🎯 Combinada del día</h3><span class="we-tag">${c.legs.length} patas · 1u</span></header>
      <ul class="we-legs">${c.legs.map(l => `<li><div><strong>${esc(l.away)} @ ${esc(l.home)}</strong><span>${esc(l.tip)} · ${esc(l.mlabel || '')}</span></div><em>${l.odds.toFixed(2)}</em></li>`).join('')}</ul>
      <div class="we-totals"><div class="we-tot o"><small>Cuota total (est.)</small><b>${c.odds.toFixed(2)}</b></div>
      <div class="we-tot"><small>Probabilidad</small><b>${(c.prob * 100).toFixed(1)} %</b><div class="we-bar" aria-hidden="true"><i style="width:${Math.min(100, c.prob * 100)}%"></i></div></div></div>
      <p class="we-warn"><b>Ninguna combinada es segura.</b> Cuotas estimadas (cuota justa del feed o 1.91): confirma la cuota real antes de apostar.</p>
      <p style="text-align:center;margin-top:10px"><button class="we-btn we-red" data-t5="why">¿Por qué esta combinada?</button></p></article>`;
  }

  function paint() {
    const r = T5.last; if (!r) return;
    const sp = $('we-spot'), gr = $('we-grid'), cb = $('we-combo');
    const picks = r.picks || [];
    if (sp) sp.innerHTML = spot(picks[0]);
    if (gr) gr.innerHTML = picks.length ? picks.map(card).join('') : '<div class="we-empty" style="grid-column:1/-1">Ningún pick cumple hoy los filtros de calidad. Pasar también es parte del sistema.</div>';
    if (cb) cb.innerHTML = combo(r);
    const u = $('we-upd'), d = $('we-dot'), gen = (typeof SLATE !== 'undefined' && SLATE) ? SLATE.generated : null;
    if (u) u.textContent = gen ? 'Datos del servidor: ' + new Date(gen).toLocaleString() : 'Sin conexión al servidor de datos';
    if (d) d.className = 'dot' + (gen && (Date.now() - new Date(gen).getTime()) < 3 * 3600e3 ? ' live' : '');
  }

  const orig = T5.render;
  T5.render = function () { const x = orig.apply(this, arguments); try { paint(); } catch (e) { console.error(e); } return x; };

  // Teclado en tarjetas
  document.addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && e.target.classList && e.target.classList.contains('we-card')) { e.preventDefault(); e.target.click(); } });
  // Iconos de deporte: filtran el Top 5 por deporte
  document.addEventListener('click', e => {
    const a = e.target.closest && e.target.closest('.we-sports a[data-sp]'); if (!a) return;
    T5.F.sport = (T5.F.sport === a.dataset.sp) ? '' : a.dataset.sp; try { T5.render(); } catch (x) { }
  });
  try { T5.render(); } catch (e) { }
})();
