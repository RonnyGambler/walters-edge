# WolfEdge — backend (FastAPI) · Render + Neon + cron-job.org (v7)

Creado y desarrollado por **Ronny Aragón Ysalgue** · © 2026 WolfEdge · *El Edge de la manada*

Herramienta de análisis estadístico basada en el método de Billy Walters. **No coloca apuestas ni garantiza ganancias.**

## ⚠️ Lee esto primero: disponibilidad por país
Los **Términos de Servicio de Render (sección 1.8, control de exportaciones)** prohíben usar el servicio a quien esté ubicado en una región sancionada y **nombran Cuba** expresamente. Otros proveedores (GitHub, Neon, cron-job.org, UptimeRobot…) tienen sus propias condiciones. Esta guía describe el despliegue técnico, pero **tú eres quien debe comprobar que puedes abrir cuentas y usar cada servicio según sus términos**. Este proyecto no incluye ni recomienda métodos para eludir restricciones de ningún proveedor. Si no puedes usar Render: el código es independiente del hosting (cualquier plataforma que ejecute Python 3.12 + PostgreSQL sirve), y la página de GitHub Pages sigue funcionando en **modo estático** sin servidor.

## Qué es cada pieza
| Pieza | Servicio | Para qué |
|---|---|---|
| Frontend | GitHub Pages (`docs/`) | La página. Funciona sola (modo estático) o conectada al backend |
| API | Render Web Service (gratis) | Login, Top 5, Combinada, admin, `/health` |
| Base de datos | **Neon** (gratis, permanente) | Usuarios, historial, caché. **No uses Render PostgreSQL gratis: caduca a los 30 días** |
| Planificador | **cron-job.org** | Llama a `/api/cron/*` (en lugar de Celery) |
| Anti-sleep + vigilancia | **UptimeRobot** | Ping a `/api/ping` y chequeo de `/health` |

Sin Redis y sin Celery: la caché vive en la tabla `kv_cache` de PostgreSQL. Si Redis o PostgreSQL no responden, las lecturas y escrituras de caché usan un respaldo en memoria del proceso; es temporal, no se comparte entre instancias y se pierde al reiniciar. (Existe además una variante con VM propia, Celery y Redis: `deploy/oracle-setup.sh`, `backend/requirements-extras.txt`.) El limitador de login usa memoria local si no hay `REDIS_URL` (solo una instancia); para escalar horizontalmente configura Redis. Si Redis está configurado y deja de responder, el login falla cerrado en vez de degradar a contadores locales. La IP usada por el límite de login y la auditoría parte siempre del peer TCP. `CF-Connecting-IP` solo se acepta cuando ese peer pertenece a un CIDR configurado en `TRUSTED_PROXY_IPS`; la mera presencia de `CF-Ray` no autentica un proxy. Por defecto la lista está vacía y se ignoran los headers de IP reenviada. Configura únicamente rangos de proxies que hayas verificado y no uses `--forwarded-allow-ips='*'`.

---
## Paso 1 — Subir el código a GitHub
El repo `walters-edge` ya contiene `docs/` (la página). Añade a la raíz las carpetas `backend/`, `deploy/` y el archivo `render.yaml` (ya están en este proyecto).

## Paso 2 — Base de datos en Neon
1. neon.tech → crear cuenta → *New Project* (nombre `wolfedge`).
2. En el panel: **Connection string**. Copia la URL (`postgresql://usuario:clave@ep-xxxx.neon.tech/neondb?sslmode=require`). Contiene tu contraseña: no la pegues en ningún chat ni archivo del repo.
3. El código convierte `postgresql://` en `postgresql+psycopg://` solo; si usas el host con `-pooler` desactiva los prepared statements automáticamente.

## Paso 3 — Backend en Render
1. render.com → *New +* → **Blueprint** → elige tu repo (lee `render.yaml`). *(O *Web Service* manual: Root Directory `backend`, Build `pip install -r requirements.txt`, Start `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT --no-proxy-headers`.)*
2. Variables de entorno (panel *Environment*). `JWT_SECRET` y `CRON_SECRET` se generan solos.

La configuración manual desactiva los headers de proxy por defecto. No uses `--forwarded-allow-ips='*'`: solo habilita proxy headers si puedes restringirlos a los CIDR exactos de los proxies que controlas y has verificado; la aplicación solo confía en `CF-Connecting-IP` cuando el peer TCP coincide con `TRUSTED_PROXY_IPS`.

| Variable | Valor |
|---|---|
| `DATABASE_URL` | la URL de Neon |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | tu admin inicial (10+ caracteres, letras y números) |
| `ODDS_API_KEY` | The Odds API (500 créditos/mes gratis) |
| `API_FOOTBALL_KEY` | API-Football (100 peticiones/día gratis) |
| `NEWSAPI_KEY`, `ROTOWIRE_KEY` | opcionales |
| `CORS_ORIGINS` | ya viene: `https://ronnygambler.github.io,http://localhost:5173` |
| `TRUSTED_PROXY_IPS` | opcional; CIDR separados por comas de los proxies TCP de confianza que establecen `CF-Connecting-IP`; vacío = ignorar headers reenviados |

3. Render no tiene consola en el plan gratuito, por eso **el arranque crea el admin solo** si no existe ninguno. Cuando veas en los logs `ensure_admin … creado`, **borra `ADMIN_PASSWORD`** del panel.
4. Comprueba: `https://<tu-servicio>.onrender.com/api/ping` → `{"status":"alive"}` y `/health`.

## Paso 4 — Planificador (cron-job.org) y vigilancia (UptimeRobot)
Siga **`deploy/cron-jobs.md`** (5 jobs POST con `Authorization: Bearer <CRON_SECRET>`) y **`deploy/uptimerobot.md`** (monitor `/api/ping` cada 5 min + monitor de `/health`). Lanza una vez `/api/cron/bootstrap`.

## Paso 5 — Conectar la página de GitHub Pages
En `docs/config.js` cambia `window.WOLFEDGE_BACKEND_URL = ''` por `'https://<tu-servicio>.onrender.com'`, haz commit. La página pedirá login; el Top 5 y la Combinada vendrán del servidor; el LED verde/ámbar/rojo del header refleja `/health` (consulta cada 60 s). Si el servidor duerme o falla, la página sigue visible con *“Datos temporalmente no disponibles”*.

> **Privacidad:** los archivos de `docs/` (y los datos de `docs/data/`) son públicos en GitHub Pages. El login protege lo que sirve el backend (`/api/top5`, `/api/combo`, admin), no el HTML estático.

## Usuarios (panel Admin)
Entra como admin → botón **Admin**: añadir, suspender/reactivar, eliminar (soft delete) y registro de auditoría. Un usuario suspendido o eliminado pierde el acceso al instante. No se puede suspender ni borrar al último admin.

## Autenticación de WebSockets
Los canales `/ws/matches` y `/ws/top5` requieren un ticket efímero. El cliente autenticado debe:
1. Enviar `POST /api/auth/ws-ticket` con `Authorization: Bearer <access_token>`.
2. Conectar al WebSocket correspondiente usando `?ticket=<ticket>` en la URL.
3. Solicitar un ticket nuevo para cada conexión: dura 60 segundos y se consume una sola vez.

No envíes el JWT de acceso en la URL del WebSocket. Si el ticket expira, se reutiliza o no es válido, el servidor rechaza la conexión.
## Fuentes de datos

Consulta [`docs/data-sources.md`](docs/data-sources.md) para conocer las fuentes gratuitas, sus límites, licencias, qué está realmente conectado y qué datos (como lineups/lesiones) todavía no están disponibles. No se deben interpretar campos ausentes como confirmaciones de que un jugador está disponible.

## Cómo funciona
- **Fórmula Walters** (`engine/walters.py`): power ratings, ajustes (lesiones, viaje, descanso, clima, localía por liga), Delta frente a la línea real de la casa, Edge en puntos porcentuales.
- **Unidades por Edge** (`calibration.units_for_edge`): <5.5 % → 0 · 5.5–6.9 → 0.5u · 7–8.9 → 1u · 9–10.9 → 1.5u · 11–12.99 → 2u · ≥13 % → outlier y 0u. La escala live actual llega a 2u; el techo absoluto de código es 3u y las copas/supercopas se limitan a 1u. Kelly fraccional al 15 % solo como referencia.
- **Top 5** (`engine/top5.py`): Delta>0, edge≥5.5 %, datos completos, confianza≥media, diversificación por deporte/liga/mercado/partido.
- **Combinada** (`engine/combo.py`): 2–5 patas, nunca dos del mismo partido ni equipo, edge combinado ≥5 %, siempre 1u, nunca “segura”.
- **Datos incompletos → el pick se descarta.** No se rellena nada a mano.
- **Hockey (NHL):** calendario/clasificación de `api-web.nhle.com` (sin clave). Corsi/PDO y portero titular **no** tienen fuente verificada: quedan marcados como no disponibles y bajan la confianza.

## Salud (`/health`)
`healthy` todo ok · `degraded` (HTTP 200): el planificador no ha llamado en >10 min, el Top 5 tiene >26 h o las cuotas >60 min · `unhealthy` (HTTP 503): base de datos caída.

## Límites de la capa gratuita y mitigación
- **Render gratis** duerme tras ~15 min sin tráfico → UptimeRobot cada 5 min. Pocas horas de instancia al mes y poca RAM: un solo servicio, un solo proceso, sin Playwright. Verifica los límites vigentes en la documentación de Render.
- **Neon** suspende el cómputo por inactividad: la primera consulta tras un rato puede tardar ~1 s (el pool recicla conexiones).
- **The Odds API**: 500 créditos/mes → el código limita el gasto con `ODDS_DAILY_CREDIT_BUDGET`. **API-Football**: 100/día, respuestas cacheadas.

## Solución de problemas
| Síntoma | Causa / arreglo |
|---|---|
| La primera petición tarda 30–60 s | Render estaba dormido. Comprueba el monitor de `/api/ping` |
| Los jobs de cron-job.org salen en rojo por timeout | Primer arranque en frío; la petición suele llegar igualmente. Si se repite, sube el *timeout* a 30 s |
| `401` en `/api/cron/*` | El `Bearer` no coincide con `CRON_SECRET` |
| `503` en `/api/cron/*` | Falta `CRON_SECRET` en Render |
| `/health` → `degraded` (`cron_scheduler: stale`) | cron-job.org no está llamando; revisa su historial |
| `/health` → `unhealthy` | `DATABASE_URL` incorrecta o Neon suspendido; revisa los logs |
| La página dice “Datos temporalmente no disponibles” | El backend no responde (dormido, caído o URL mal puesta en `config.js`) |
| Login: demasiados intentos | Límite de 5 intentos por IP cada 15 min |
| Build de Render falla en `bcrypt` | Mantén `bcrypt==4.0.1` (passlib no es compatible con versiones ≥4.1) |

## Desarrollo y pruebas
```
cd backend && python -m pytest -q tests app/engine
```
La CI crea PostgreSQL 16, aplica todas las migraciones y ejecuta pruebas de integración para locks, rotación de refresh, tickets WebSocket, suspensión/logout concurrentes y protección del último administrador. Las pruebas PostgreSQL locales requieren `DATABASE_URL` apuntando a una base de pruebas aislada.

## Seguridad
JWT HS256 con algoritmo fijado, `iss`/`aud`/`exp` obligatorios, access 30 min y refresh 7 días con rotación. Refresh, logout y suspensión se serializan sobre la fila del usuario para impedir que una renovación concurrente sobreviva a una revocación; reutilizar un refresh revoca su familia. Cada fixture del pipeline se procesa en un savepoint para que un error de persistencia no deje escrituras parciales; el límite de almacenamiento valida probabilidades, edge, odds, stake, calibración y flags antes de guardar; la base de datos aplica además checks para probabilidades, resultado y stakes positivos calibrados dentro de la banda permitida. La sincronización live e histórica de fútbol comparte la misma identidad API-Football `af-<id>` y el mismo upsert validado. Bcrypt; 5 logins/15 min; headers de IP solo desde CIDR proxy confiables; CRON_SECRET con comparación en tiempo constante. WebSockets requieren tickets aleatorios de un solo uso, de 60 s, vinculados a usuarios activos y con validación de Origin. La reducción concurrente de privilegios no puede dejar el sistema sin administrador activo. Las salidas del ledger se escriben mediante reemplazo atómico; el cargador verifica hashes, IDs únicos y stake cero, y carga también los meses futuros del slate antes de registrar. Las duplicaciones históricas pendientes de enero de 2027 se conservaron en cuarentena con sus hashes originales. Ninguna clave de API en el frontend (`grep -r API_KEY docs/` vacío). Los tokens del navegador están en `localStorage` (así lo pide el diseño): un fallo XSS los expondría, por eso toda salida se escapa.
