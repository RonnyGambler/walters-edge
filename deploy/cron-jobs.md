# cron-job.org — planificador externo (sustituye a Celery)

Render gratuito no admite procesos en segundo plano, así que **cron-job.org** llama a tu API y esta ejecuta cada tarea.

Necesitas dos datos:
- `URL_BASE` = `https://<tu-servicio>.onrender.com` (la ves en el panel de Render)
- `CRON_SECRET` = Render → tu servicio → **Environment** → `CRON_SECRET` (se generó solo; copia el valor, no lo compartas)

## Crear cada job (cron-job.org → *Create cronjob*)
En la pestaña **Advanced**: Request method **POST**, y en *Headers* añade  
`Authorization` = `Bearer <CRON_SECRET>`   (la palabra Bearer, un espacio y el secreto).  
Pestaña **Common**: *Request timeout* = 30 s (la API responde `202` al instante y trabaja en segundo plano). Activa *Notify me on failure*.

| # | Título | URL | Frecuencia (Schedule → "Every…") |
|---|--------|-----|----------------------------------|
| 1 | wolfedge live odds | `URL_BASE/api/cron/refresh-live-odds` | cada **5 minutos** |
| 2 | wolfedge prematch odds | `URL_BASE/api/cron/refresh-prematch-odds` | cada **15 minutos** |
| 3 | wolfedge injuries | `URL_BASE/api/cron/refresh-injuries` | cada **2 horas** |
| 4 | wolfedge weather | `URL_BASE/api/cron/refresh-weather` | cada **6 horas** |
| 5 | wolfedge ratings + Top 5 | `URL_BASE/api/cron/recalculate-ratings` | **diario 00:00 UTC** (Time zone: UTC) |

Opcionales: `refresh-news` (cada 3 h) y `regenerate-top5` (cada 2 h; regenera Top 5 y Combinada entre recálculos diarios).

**Shadow SOC (sin apuestas ni llamadas a proveedores):** añade un job POST a `URL_BASE/api/cron/collect-soccer-shadow` cada 2 horas para guardar pronósticos 1X2 inmutables a partir de datos xG verificados que ya estén en la base de datos. Si falta historial suficiente, el colector omite el partido. NBA no se incluye porque todavía no hay un vínculo verificado entre el calendario interno y el ID de partido del proveedor.

**Primera vez:** lanza UNA vez `POST URL_BASE/api/cron/bootstrap` (puedes usar el botón *Test run* de un job temporal). Carga el histórico, calcula los ratings y genera el primer Top 5.

## Respuestas
- `202 {"status":"started"}` → tarea lanzada. `202 {"status":"already_running"}` → la anterior no ha terminado (normal, no es error).
- `401` → el secreto no coincide. `503` → `CRON_SECRET` no está definido en Render.
- Si tras un rato `/health` dice `degraded` con `cron_scheduler: stale`, cron-job.org no está llamando (revisa el historial del job).

## Probar a mano (sustituye los datos)
```
curl -i -X POST https://<tu-servicio>.onrender.com/api/cron/refresh-prematch-odds -H "Authorization: Bearer <CRON_SECRET>"
```
