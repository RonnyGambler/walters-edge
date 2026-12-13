# UptimeRobot — keep-alive + vigilancia de salud (plan gratuito)

Render gratuito **duerme el servicio tras 15 min sin tráfico**. Un ping cada 5 min lo mantiene despierto; el segundo monitor vigila `/health`.

## Monitor 1 — Keep-alive
1. uptimerobot.com → crear cuenta → *Add New Monitor*.
2. Monitor Type: **HTTP(s)** · Friendly Name: `wolfedge ping` · URL: `https://<tu-servicio>.onrender.com/api/ping`
3. Monitoring Interval: **5 minutes** · Alert Contacts: tu email → *Create Monitor*.

`/api/ping` responde `{"status":"alive"}` sin tocar la base de datos, así que no despierta Neon sin necesidad.

## Monitor 2 — Salud del sistema
1. *Add New Monitor* → Type: **Keyword** · Name: `wolfedge health` · URL: `https://<tu-servicio>.onrender.com/health`
2. Keyword: `"status":"unhealthy"` · Alert When: **Keyword Exists** (avisa si la BD está caída).
3. Interval: 5 minutes · Alert contact: tu email.
4. (Opcional) tercer monitor Keyword con `"status":"degraded"` → *Keyword Exists*: te avisa si cron-job.org dejó de llamar o el Top 5 tiene más de 26 h.

HTTP 503 (unhealthy) también lo detecta el tipo HTTP(s) normal.

> Aviso de límites: el plan gratuito de Render da ~750 horas de instancia al mes; mantener UN servicio despierto 24/7 (~744 h) cabe justo. No despliegues un segundo servicio gratuito en la misma cuenta.
