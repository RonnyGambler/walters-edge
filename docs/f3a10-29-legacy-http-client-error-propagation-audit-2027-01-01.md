# F3a.10.29 — Auditoría de pérdida de errores en clientes HTTP legacy

Fecha: 2027-01-01  
Rama: `staging/p0-security`  
Estado: auditoría estática completada; sin cambios de runtime.

## Alcance

Se revisaron `backend/app/providers/http_clients.py`, sus consumidores en `backend/app/engine/pipeline.py` y el uso de diagnóstico en `scripts/smoke_test.py`. No se ejecutaron clientes ni proveedores reales.

## Hallazgos por cliente y consumidor

### ApiFootballClient

- `key()` ausente: `fixtures()` / `leagues()` devuelven `None` vía `_r()`.
- `Base.get()` devuelve `None` si se agota el presupuesto, si HTTP no devuelve 200, si JSON falla o si el payload contiene `errors`.
- `Data._soc_sync()` interpreta `None` como ausencia de fixtures y continúa con el conjunto local. Esto confunde fallo de fuente con respuesta válida vacía.
- `Data._soc_sync()` también usa `leagues()` dentro del resolver de competiciones; una consulta fallida puede parecer una lista válida sin resoluciones.

**Riesgo:** la sincronización de fixtures Soccer puede degradarse silenciosamente y ocultar la indisponibilidad de la fuente. Debe migrarse primero, separando respuesta vacía válida de fallo de transporte, respuesta, configuración y presupuesto.

### TheOddsApiClient

- `sports()` devuelve `None` si falta clave o si `Base.get()` falla.
- El consumidor productivo localizado es `Data._events()`, para descubrir claves de competiciones tipo copa. Si no se encuentra una clave, el método termina devolviendo `[]`, que puede confundirse con mercado sin eventos.
- `spreads()` aparece en `scripts/smoke_test.py`; no se encontró un consumidor productivo en el pipeline. El pipeline principal obtiene cuotas por `ProviderRegistry.call("odds", ...)`, no por este método.
- `spend()` traduce `SourceError` de reserva de créditos a `False`; `Base.get()` convierte el agotamiento en `None`.

**Riesgo:** la falta de clave, presupuesto o respuesta puede confundirse con ausencia de eventos. No migrar `spreads()` como si fuera el camino productivo de cuotas; mantenerlo como cliente legacy/diagnóstico hasta confirmar otros consumidores.

### OpenMeteoClient

- `geocode()` devuelve `None` si no hay resultado o si el cliente subyacente falla.
- `at()` devuelve `None` ante estructura inválida o datos ausentes.
- `Data.weather()` trata geocodificación fallida o coordenadas ausentes como weather no disponible.

**Riesgo:** weather es contexto opcional en el pipeline; no debe provocar automáticamente que un fixture se aborte, pero tampoco se debe presentar fallo técnico como observación meteorológica vacía/cero. La migración debe conservar un estado explícito de disponibilidad y una política de degradación opcional.

## Contrato común observado

`Base.get()` mezcla al menos cinco estados distintos en `None`:
1. clave ausente;
2. presupuesto agotado;
3. error de transporte / timeout;
4. HTTP no-200 o JSON/payload inválido;
5. payload de API con campo `errors`.

Las operaciones de caché y presupuesto ocurren parcialmente fuera del bloque de captura HTTP; sus fallos pueden propagarse. No convertir errores de persistencia o reserva en errores recuperables de proveedor.

## Secuencia recomendada de migración

1. **F3a.10.30 — ApiFootball fixtures/leagues:** introducir excepciones tipadas en el cliente y tests fake para distinguir lista vacía válida de clave ausente, presupuesto, transporte y respuesta inválida. Actualizar `_soc_sync()` para que un error terminal no se interprete como cero fixtures ni se convierta en una sincronización silenciosa.
2. **F3a.10.31 — TheOddsApiClient.sports:** migrar solo el descubrimiento de competiciones y documentar el comportamiento de copa cuando el catálogo no está disponible. No alterar el registry de cuotas.
3. **F3a.10.32 — OpenMeteo:** preservar la naturaleza opcional de weather con estado explícito de dato ausente/fallo, sin bloquear fixtures ni convertir ausencia en cero.
4. Revisar `spreads()` y smoke test solo después de verificar consumidores adicionales; no llamar a proveedores reales.

## Guardrails

No se hicieron llamadas de red, backfills, reservas de presupuesto, ni consumo de créditos. No se tocaron Cloudflare, frontend, stakes, calibración, migraciones, `main`, merge ni despliegue. La auditoría no certifica que el resto de consumidores externos no documentados esté libre de usos indirectos; se limita al código localizado en el repositorio.
