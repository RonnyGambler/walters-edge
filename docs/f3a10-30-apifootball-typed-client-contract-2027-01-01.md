# F3a.10.30 — Contrato tipado del cliente legacy API-Football

Fecha: 2027-01-01  
Rama: `staging/p0-security`  
Estado: runtime implementado; primera ejecución CI detectó dos incompatibilidades de pruebas/harness, corregidas en el seguimiento.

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

## Reconciliación CI inicial y correcciones

La ejecución `53182552245` sobre el SHA de pruebas `8744ac89aed7a52a8bae56a1942e9db79e4dc280` terminó con 1068 pruebas aprobadas y 6 fallidas. Una prueba antigua esperaba que cualquier `RuntimeError` del resolver se convirtiera en lookup negativo; se actualizó para verificar que el error inesperado se propaga en lugar de cachearse como ausencia. Las otras cinco fallas procedían de `scripts/ledger.py::load_engine()`, que precreaba `wl_app.config` como namespace package y evitaba ejecutar `config/__init__.py`, haciendo que `from .config import settings` recibiera el submódulo en lugar del objeto Settings. Se corrige el loader para permitir la importación real del paquete de configuración. Ninguna de estas correcciones habilita llamadas de red o gasto.

## Seguimiento F3a.10.31–32 — clientes de catálogo y clima

La rama ya contiene el camino tipado de `TheOddsApiClient.sports()`: falta de clave, presupuesto agotado, transporte, credenciales rechazadas y catálogo inválido se distinguen; una lista vacía explícita permanece válida. `Data._events()` propaga la indisponibilidad del catálogo de copas. Se añadieron pruebas offline para estos casos y para el consumidor, sin llamadas reales ni créditos.

También se verificó que `OpenMeteoClient.geocode()` y `at()` usan `get_typed()`; el consumidor `Data.weather()` captura solo `SourceError` y degrada a contexto ausente, no a temperatura cero. Se añadieron pruebas para geocodificación vacía, payload inválido, fallo de transporte, forecast sin temperatura, degradación opcional y propagación de bugs inesperados. La implementación no añade peso al modelo ni convierte ausencia de clima en una señal.


## Corrección F3a.10.32 — validación estricta de geocoding y tests

El primer CI del seguimiento (#1332, SHA `6ea297c321085675b51ce016e2b746fed0f6cb90`) terminó con 1085 pruebas aprobadas y tres fallidas. Dos fallos eran referencias de fecha incorrectas en los tests del consumidor; se corrigieron para usar el alias `datetime as dt` ya importado. El tercero reveló que `results: {}` se convertía silenciosamente en lista vacía mediante `or []`. Ahora solo se usa lista vacía cuando el campo está ausente; un valor presente con forma incorrecta se rechaza como `ProviderResponseError`. No se altera la semántica de una lista vacía válida. La corrección es offline y no consume API ni créditos.
