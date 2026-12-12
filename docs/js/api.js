/* WolfEdgeAPI — cliente del backend. Tokens en localStorage; Authorization: Bearer en cada petición;
   ante 401 intenta renovar con /api/auth/refresh y reintenta UNA vez; si el refresh falla, pide login;
   si el backend no responde lanza BackendDown (la UI muestra "Datos temporalmente no disponibles" sin romperse). */
class BackendDown extends Error { constructor(m) { super(m || 'Datos temporalmente no disponibles'); this.name = 'BackendDown'; } }
class AuthRequired extends Error { constructor() { super('Sesión caducada'); this.name = 'AuthRequired'; } }
class ApiError extends Error { constructor(status, message) { super(message); this.status = status; this.name = 'ApiError'; } }

class WolfEdgeAPI {
  constructor(base, { onAuthRequired } = {}) {
    this.base = String(base || '').replace(/\/+$/, '');
    this.onAuthRequired = onAuthRequired || (() => {});
    this.KEY = 'wolfedge_tokens';
    this._refreshing = null;
  }
  get tokens() { try { return JSON.parse(localStorage.getItem(this.KEY) || 'null'); } catch (e) { return null; } }
  set tokens(t) { try { t ? localStorage.setItem(this.KEY, JSON.stringify(t)) : localStorage.removeItem(this.KEY); } catch (e) {} }
  get user() { const t = this.tokens; return t && t.user; }
  get loggedIn() { const t = this.tokens; return !!(t && t.refresh_token); }

  async _fetch(path, opts = {}, auth = true) {
    const h = Object.assign({ Accept: 'application/json' }, opts.headers || {});
    if (opts.body) h['Content-Type'] = 'application/json';
    const t = this.tokens;
    if (auth && t && t.access_token) h.Authorization = 'Bearer ' + t.access_token;
    let r;
    try { r = await fetch(this.base + path, Object.assign({}, opts, { headers: h, body: opts.body ? JSON.stringify(opts.body) : undefined })); }
    catch (e) { throw new BackendDown(); }
    return r;
  }
  async _json(r) {
    let data = null; try { data = await r.json(); } catch (e) {}
    if (r.status >= 502 && r.status <= 504) throw new BackendDown();
    if (!r.ok) throw new ApiError(r.status, (data && (data.detail || data.message)) || ('Error ' + r.status));
    return data;
  }
  _save(d) { this.tokens = { access_token: d.access_token, refresh_token: d.refresh_token, user: d.user, refresh_expires_at: d.refresh_expires_at }; }

  async refresh() {
    if (this._refreshing) return this._refreshing;               // una sola renovación a la vez
    const t = this.tokens;
    if (!t || !t.refresh_token) throw new AuthRequired();
    this._refreshing = (async () => {
      const r = await this._fetch('/api/auth/refresh', { method: 'POST', body: { refresh_token: t.refresh_token } }, false);
      if (r.status === 401 || r.status === 422) { this.tokens = null; throw new AuthRequired(); }
      this._save(await this._json(r));
    })();
    try { await this._refreshing; } finally { this._refreshing = null; }
  }
  async request(path, opts = {}, retry = true) {
    const r = await this._fetch(path, opts);
    if (r.status === 401 && retry) {
      try { await this.refresh(); } catch (e) { if (e instanceof AuthRequired) { this.onAuthRequired(); } throw e; }
      return this.request(path, opts, false);                    // reintento único
    }
    if (r.status === 401) { this.tokens = null; this.onAuthRequired(); throw new AuthRequired(); }
    return this._json(r);
  }
  async login(email, password) {
    const r = await this._fetch('/api/auth/login', { method: 'POST', body: { email, password } }, false);
    if (r.status === 429) throw new ApiError(429, 'Demasiados intentos. Espera 15 minutos.');
    const d = await this._json(r); this._save(d); return d.user;
  }
  async logout() {
    const t = this.tokens;
    try { if (t) await this._fetch('/api/auth/logout', { method: 'POST', body: { refresh_token: t.refresh_token } }); } catch (e) {}
    this.tokens = null;
  }
  me() { return this.request('/api/auth/me'); }
  getTop5(date) { return this.request('/api/top5' + (date ? '?date=' + encodeURIComponent(date) : '')); }
  getCombo(date) { return this.request('/api/combo' + (date ? '?date=' + encodeURIComponent(date) : '')); }
  listUsers() { return this.request('/api/admin/users'); }
  addUser(u) { return this.request('/api/admin/users', { method: 'POST', body: u }); }
  patchUser(email, p) { return this.request('/api/admin/users/' + encodeURIComponent(email), { method: 'PATCH', body: p }); }
  deleteUser(email) { return this.request('/api/admin/users/' + encodeURIComponent(email), { method: 'DELETE' }); }
  audit(limit = 100) { return this.request('/api/admin/audit?limit=' + limit); }
  /* /health es público (sin auth). 503 = unhealthy: también trae JSON con el detalle. */
  async getHealth() {
    let r; try { r = await fetch(this.base + '/health', { cache: 'no-store' }); } catch (e) { return { status: 'unreachable', checks: {} }; }
    try { return await r.json(); } catch (e) { return { status: 'unreachable', checks: {} }; }
  }
}
window.WolfEdgeAPI = WolfEdgeAPI; window.BackendDown = BackendDown; window.AuthRequired = AuthRequired; window.ApiError = ApiError;
