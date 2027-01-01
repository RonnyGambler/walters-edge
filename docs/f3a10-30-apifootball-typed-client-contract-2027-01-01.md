# F3a.10.30 — Contrato tipado del cliente legacy API-Football

Fecha: 2027-01-01  
Rama: `staging/p0-security`  
Estado: runtime y pruebas escritos; CI pendiente para el SHA final de pruebas.

## Cambios

- Se añadió `Base.get_typed()` como ruta estricta y opt-in. El método legacy `Base.get()` permanece intacto para que Odds API y Open-Meteo no cambien de semántica en este bloque.
- `ApiFootballClient._r()` usa `get_typed()` y deja de devolver `None` ante ausencia de clave, presupuesto agotado, fallos HTTP/JSON o payload inválido.
- Mapeo:
  - clave ausente y HTTP 401/403 → `ProviderConfigurationError`;
  - timeout/conexión/429/5xx → `ProviderTransportError`;
  - otros 4xx, JSON inválido, API `errors` o campo `response` no-lista → `ProviderResponseError`;
  - presupuesto agotado → `ProviderUnavailable`;
  - lista vacía explícita → respuesta válida `data=[]`, no fallo.
- Errores de caché y de reserva de presupuesto se propagan; no se convierten en errores de fuente recuperables.
- `competition_resolver.resolve()` ya no captura `Exception` para convertir fallos de fetch/normalización en lookup negativo cacheado. Un catálogo válido sin coincidencia sigue siendo `None`; fallos técnicos y bugs se propagan.
- `Data._soc_sync()` recibe errores tipados desde fixtures/leagues y no puede confundirlos con una lista vacía. El comportamiento válido de respuesta vacía permanece intacto.

## Pruebas añadidas

En `backend/tests/test_legacy_http_clients.py`:
- lista vacía válida;
- clave ausente;
- presupuesto agotado;
- fallo de transporte;
- HTTP 429, HTTP 401;
- JSON inválido;
- payload API con errores;
- campo response inválido;
- fallo de escritura de caché;
- resolver no cachea fallos técnicos como resultado negativo;
- sincronización Soccer propaga indisponibilidad.

Todas las pruebas usan fake clients/cache y no hacen red ni consumen créditos.

## Alcance no incluido

- No se cambió el método legacy `Base.get()` ni se migraron TheOddsApiClient/OpenMeteoClient.
- No se modificó el registry de cuotas ni su contrato.
- No se ejecutaron proveedores, backfills, smoke tests de red o reservas de presupuesto.
- No se tocaron Cloudflare, frontend, stakes, calibración, migraciones, main, merge ni despliegue.

## CI previo relacionado

La prueba corregida de F3a.10.28 se aprobó en run `53182356693`, SHA `0b33df292aea242534026d8dc83ce450feef4116`: 1062 passed, 17 warnings, 39 subtests passed. Este resultado valida ese SHA y no sustituye el CI pendiente de F3a.10.30.
