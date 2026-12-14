/* WolfEdge — modo backend: login, Top 5 y Combinada del servidor, LED de salud y panel de administración.
   Solo se activa si config.js define WOLFEDGE_BACKEND_URL. Sin URL no hace nada (modo estático). */
(function () {
  const URL_ = (window.WOLFEDGE_BACKEND_URL || '').trim();
  if (!URL_) return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = id => document.getElementById(id);
  const api = new WolfEdgeAPI(URL_, { onAuthRequired: () => showLogin('Tu sesión caducó. Inicia sesión de nuevo.') });
  window.WE = { api };
  // antes del login no se pinta nada del Top 5 local; tras el login, lo sirve el backend
  if (window.T5) T5.render = () => { if (api.loggedIn) loadServer(); else if ($('picks')) $('picks').innerHTML = ''; };
  const DOWN = '<div class="card warn" role="status">⚠ Datos temporalmente no disponibles. El servidor no responde; reintentando…</div>';

  /* ---------- estilos ---------- */
  const st = document.createElement('style');
  st.textContent = `#weLogin{position:fixed;inset:0;z-index:100;display:none;align-items:center;justify-content:center;padding:16px;background:radial-gradient(circle at 30% 20%,#1C2438,#0A0E1A 70%)}
#weLogin::before{content:"";position:absolute;inset:0;background-image:linear-gradient(#fff 1px,transparent 1px),linear-gradient(90deg,#fff 1px,transparent 1px);background-size:32px 32px;opacity:.03;pointer-events:none}
.weCard{position:relative;width:min(380px,100%);background:rgba(19,26,43,.85);backdrop-filter:blur(10px);border:1px solid var(--line);border-radius:16px;padding:22px}
.weCard h2{margin:8px 0 2px;text-align:center}.weCard .brand{justify-content:center}
.weErr{color:var(--bad);font-size:13px;min-height:18px;margin:6px 0}
#weLed{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--text-muted);margin:0 6px;vertical-align:middle;cursor:help}
#weLed.healthy{background:var(--ac)}#weLed.degraded{background:var(--warn)}#weLed.unhealthy,#weLed.unreachable{background:var(--bad)}
.weBar{display:flex;gap:8px;align-items:center;justify-content:flex-end;font-size:12px;color:var(--mut);margin:4px 0}
.weAv{width:26px;height:26px;border-radius:50%;background:var(--bg-elevated);border:1px solid var(--accent-gold);display:inline-flex;align-items:center;justify-content:center;font-weight:700;font-size:11px;color:var(--accent-gold)}
table.wt{width:100%;border-collapse:collapse;font-size:13px}table.wt td,table.wt th{padding:6px 4px;border-top:1px solid var(--line);text-align:left}`;
  document.head.appendChild(st);

  /* ---------- login ---------- */
  const login = document.createElement('div'); login.id = 'weLogin';
  login.innerHTML = `<form class="weCard" id="weForm" autocomplete="on"><div class="brand"><img src="img/logo-icon.svg" alt="" width="44" height="44"><div><h1 style="margin:0">Wolf<span>Edge</span></h1></div></div>
  <h2 style="font-size:16px">Acceso privado</h2><div class="mut" style="text-align:center;font-size:13px;margin-bottom:10px">El Edge de la manada</div>
  <label for="weEmail">Email</label><input id="weEmail" type="email" required autocomplete="username" maxlength="254">
  <label for="wePass" style="margin-top:8px">Contraseña</label><input id="wePass" type="password" required autocomplete="current-password" maxlength="200">
  <div class="weErr" id="weErr" role="alert"></div><button id="weGo" type="submit">Entrar</button>
  <div class="mut" style="text-align:center;font-size:11px;margin-top:14px">WolfEdge © 2026 · Ronny Aragón Ysalgue · <a href="#" id="weAbout">Acerca de</a></div></form>`;
  document.body.appendChild(login);
  function showLogin(msg) { login.style.display = 'flex'; $('weErr').textContent = msg || ''; if (window.T5) T5.stopBackend && T5.stopBackend(); }
  function hideLogin() { login.style.display = 'none'; }
  $('weAbout').onclick = e => { e.preventDefault(); if (window.T5) { T5.modal = { about: true }; T5.drawModal(); } };
  $('weForm').onsubmit = async e => {
    e.preventDefault(); const b = $('weGo'); b.disabled = true; $('weErr').textContent = '';
    try { await api.login($('weEmail').value.trim(), $('wePass').value); $('wePass').value = ''; hideLogin(); start(); }
    catch (err) { $('weErr').textContent = err instanceof BackendDown ? 'Datos temporalmente no disponibles. Inténtalo en un momento.' : (err.status === 401 ? 'Credenciales inválidas o usuario no autorizado.' : err.message); }
    b.disabled = false;
  };

  /* ---------- barra de usuario + LED ---------- */
  const bar = document.createElement('div'); bar.className = 'weBar'; bar.id = 'weBar';
  const brand = document.querySelector('header.we-top'); (brand ? brand.parentNode : document.body).insertBefore(bar, brand ? brand.nextSibling : document.body.firstChild);
  function drawBar() {
    const u = api.user; if (!u) { bar.innerHTML = '<span id="weLedWrap"></span>'; return; }
    bar.innerHTML = `<span id="weLedWrap"><span id="weLed" tabindex="0" role="img" aria-label="Estado del sistema"></span><span id="weLedTxt">comprobando…</span></span>
      <span class="weAv" title="${esc(u.email)}" aria-label="Usuario ${esc(u.email)}">${esc(u.email.slice(0, 2).toUpperCase())}</span>
      ${u.role === 'admin' ? '<button class="sm sec" id="weAdm">Admin</button>' : ''}<button class="sm sec" id="weOut">Salir</button>`;
    $('weOut').onclick = async () => { await api.logout(); drawBar(); showLogin(''); };
    if ($('weAdm')) $('weAdm').onclick = openAdmin;
    pollHealth();
  }
  const LBL = { healthy: 'sistema OK', degraded: 'degradado', unhealthy: 'caído', unreachable: 'sin conexión' };
  function ageTxt(c) { return c && typeof c === 'object' ? (c.status === 'ok' ? 'ok' : c.status === 'never' ? 'sin datos' : 'retrasado') + (c.age_minutes != null ? ' (' + Math.round(c.age_minutes) + ' min)' : '') : String(c); }
  async function pollHealth() {
    const h = await api.getHealth(), led = $('weLed'); if (!led) return;
    led.className = h.status; $('weLedTxt').textContent = LBL[h.status] || h.status;
    const c = h.checks || {};
    led.title = 'Base de datos: ' + ageTxt(c.database) + '\nRedis: ' + ageTxt(c.redis) + '\nCelery: ' + ageTxt(c.celery_worker) + '\nÚltimo Top 5: ' + ageTxt(c.last_top5_generation) + '\nÚltimas cuotas: ' + ageTxt(c.last_odds_refresh);
  }

  /* ---------- Top 5 y Combinada desde el servidor ---------- */
  const t5card = p => {
    const col = { alta: 'var(--ac)', media: 'var(--warn)', baja: 'var(--bad)' }[p.confidence] || 'var(--mut)', medal = ['🥇', '🥈', '🥉'][p.rank - 1] || '#' + p.rank;
    return `<div class="card pick"><div class="row"><div><div class="rank">${medal} ${esc(p.league)} · ${esc(String(p.kickoff).slice(0, 16).replace('T', ' '))} UTC</div><div class="big">${esc(p.market)}</div>
    <div class="mut" style="font-size:13px">${esc(p.away)} @ ${esc(p.home)}</div></div><div style="text-align:right"><div style="font-weight:700;font-family:var(--mono)">${esc(p.units)}u</div><div class="mut" style="font-size:12px;font-family:var(--mono)">cuota ${esc(p.odds)}</div></div></div>
    <div style="margin:6px 0;font-size:13px;font-family:var(--mono)">Δ ${esc(p.delta)} · Edge ${esc(p.edge_pct)} % · prob ${(p.model_probability * 100).toFixed(0)} %</div>
    <div title="Confianza ${esc(p.confidence_score)}/100" style="height:6px;background:var(--line);border-radius:4px;overflow:hidden"><div style="height:100%;width:${Math.max(0, Math.min(100, +p.confidence_score || 0))}%;background:${col}"></div></div>
    <div class="mut" style="font-size:12px">confianza ${esc(p.confidence)} (${esc(p.confidence_score)})</div><div style="font-size:13px;margin-top:4px">${esc(p.reasoning)}</div>
    ${p.warning ? '<div class="warn" style="font-size:12px">⚠ ' + esc(p.warning) + '</div>' : ''}<div class="mut" style="font-size:11px;margin-top:4px">Fuentes: ${esc((p.sources || []).join(', '))}</div></div>`;
  };
  const comboCard = (r) => {
    let h = '<h2 style="margin:16px 0 6px;font-size:17px">🎯 Combinada del Día</h2>';
    if (!r.combo) return h + `<div class="card mut">${esc(r.message)}<div class="mut" style="font-size:12px;margin-top:6px">${esc(r.warning)}</div></div>`;
    const c = r.combo;
    return h + `<div class="card pick" style="border-left-color:var(--accent-gold)"><div class="row"><b>${esc(c.n_legs)} patas · 1u</b><span class="tag g">Edge ${esc(c.combined_edge_pct)} %</span></div>
    <div style="height:10px;border-radius:5px;overflow:hidden;background:var(--line);margin:8px 0"><div style="width:${Math.min(100, c.combined_probability * 100)}%;height:100%;background:var(--ac)"></div></div>
    <div class="mut" style="font-size:12px;font-family:var(--mono)">Prob. ${(c.combined_probability * 100).toFixed(1)} % · cuota ${esc(c.combined_odds)} · EV ${(c.ev_per_unit * 100).toFixed(1)} %</div>
    ${c.legs.map(l => `<div class="row" style="font-size:13px;padding:3px 0"><span>${esc(l.tip)} <span class="mut">· ${esc(l.away)} @ ${esc(l.home)}</span></span><span class="mut" style="font-family:var(--mono)">${esc(l.odds)}</span></div>`).join('')}
    <div class="warn" style="font-size:12px;margin-top:6px">⚠ ${esc(r.warning)} Ninguna combinada es segura. Confirma la cuota real antes de apostar.</div></div>`;
  };
  let timer = null;
  async function loadServer() {
    const box = $('picks'); if (!box) return;
    try {
      const [t, c] = await Promise.all([api.getTop5(), api.getCombo()]);
      let h = `<div class="mut" style="font-size:12px"><span class="dot live"></span>Servidor · generado ${esc(String(t.generated_at || '').slice(0, 16).replace('T', ' '))} UTC · ${esc(t.n_candidates)} oportunidades analizadas</div>`;
      h += t.picks.length ? '<div>' + t.picks.map(t5card).join('') + '</div>' : '<div class="card mut">Hoy ningún pick supera los filtros de calidad.</div>';
      if (t.warning) h += '<div class="card warn" style="font-size:12px">⚠ ' + esc(t.warning) + '</div>';
      h += comboCard(c) + '<div class="disc">Análisis estadístico. No garantiza ganancias. La app no coloca apuestas. Apuesta solo lo que puedas permitirte perder.</div>';
      box.innerHTML = h;
    } catch (e) {
      if (e instanceof BackendDown) box.innerHTML = DOWN;       // la página sigue visible
      else if (!(e instanceof AuthRequired)) box.innerHTML = '<div class="card warn">⚠ ' + esc(e.message) + '</div>';
    }
  }
  function start() { drawBar(); if (window.T5) { T5.render = loadServer; T5.stopBackend = () => { clearInterval(timer); clearInterval(window.__weH); }; } loadServer(); clearInterval(timer); timer = setInterval(loadServer, 120000);
    clearInterval(window.__weH); window.__weH = setInterval(pollHealth, 60000); }

  /* ---------- panel de administración ---------- */
  async function openAdmin() {
    let m = $('weAdmin'); if (!m) { m = document.createElement('div'); m.id = 'weAdmin'; document.body.appendChild(m); }
    m.innerHTML = '<div class="mback"><div class="mbox"><div class="mut">Cargando…</div></div></div>';
    try {
      const [u, a] = await Promise.all([api.listUsers(), api.audit(50)]);
      const me = api.user.email;
      m.innerHTML = `<div class="mback" id="weAdBack"><div class="mbox"><button class="sm sec" id="weAdClose" style="float:right">Cerrar</button>
      <h2 style="margin-top:0">Panel de administración — Ronny Aragón Ysalgue (Admin)</h2>
      <form id="weAdd" class="grid" style="margin-bottom:10px"><div><label>Email</label><input name="email" type="email" required></div><div><label>Contraseña (10+ con letras y números)</label><input name="password" type="password" required minlength="10" autocomplete="new-password"></div>
      <div><label>Rol</label><select name="role"><option value="user">user</option><option value="admin">admin</option></select></div><div><label>Notas</label><input name="notes" maxlength="500"></div><button type="submit" style="grid-column:1/-1">Añadir usuario</button></form>
      <div class="weErr" id="weAdErr" role="alert"></div>
      <table class="wt"><tr><th></th><th>Email</th><th>Rol</th><th>Estado</th><th>Último acceso</th><th></th></tr>${u.users.map(x => `<tr><td><span class="weAv">${esc(x.email.slice(0, 2).toUpperCase())}</span></td><td>${esc(x.email)}</td><td>${esc(x.role)}</td><td><span class="tag ${x.status === 'active' ? 'g' : 'w'}">${esc(x.status)}</span></td><td class="mut">${esc((x.last_login || '—').slice(0, 16).replace('T', ' '))}</td>
      <td>${x.email === me || x.status === 'deleted' ? '' : `<button class="sm sec" data-ad="${x.status === 'active' ? 'suspended' : 'active'}" data-e="${esc(x.email)}" title="${x.status === 'active' ? 'Suspender' : 'Reactivar'}">${x.status === 'active' ? 'Suspender' : 'Reactivar'}</button> <button class="sm sec" data-ad="del" data-e="${esc(x.email)}" title="Eliminar (soft delete)">Eliminar</button>`}</td></tr>`).join('')}</table>
      <details style="margin-top:12px"><summary>Registro de auditoría</summary><table class="wt">${a.audit.map(r => `<tr><td class="mut">${esc(r.at.slice(0, 16).replace('T', ' '))}</td><td>${esc(r.action)}</td><td>${esc(r.admin)}</td><td>${esc(r.target || '')}</td></tr>`).join('')}</table></details></div></div>`;
      const close = () => m.innerHTML = ''; $('weAdClose').onclick = close; $('weAdBack').onclick = e => { if (e.target.id === 'weAdBack') close(); };
      $('weAdd').onsubmit = async e => { e.preventDefault(); const f = new FormData(e.target); try { await api.addUser(Object.fromEntries(f)); openAdmin(); } catch (er) { $('weAdErr').textContent = er.message; } };
      m.querySelectorAll('[data-ad]').forEach(b => b.onclick = async () => {
        const em = b.dataset.e, act = b.dataset.ad;
        if (act === 'del' && !confirm('¿Eliminar a ' + em + '?')) return;
        try { act === 'del' ? await api.deleteUser(em) : await api.patchUser(em, { status: act }); openAdmin(); } catch (er) { $('weAdErr').textContent = er.message; }
      });
    } catch (e) { m.innerHTML = '<div class="mback"><div class="mbox"><button class="sm sec" onclick="this.closest(\'#weAdmin\').innerHTML=\'\'">Cerrar</button><p class="warn">' + esc(e instanceof BackendDown ? 'Datos temporalmente no disponibles' : e.message) + '</p></div></div>'; }
  }

  /* ---------- arranque ---------- */
  document.addEventListener('DOMContentLoaded', () => {});
  if (api.loggedIn) { hideLogin(); start(); api.me().catch(e => { if (!(e instanceof BackendDown)) showLogin(''); }); }
  else showLogin('');
})();
