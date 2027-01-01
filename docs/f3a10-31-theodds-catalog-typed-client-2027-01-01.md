# F3a.10.31 — Contrato tipado de The Odds API /sports

Fecha: 2027-01-01  
Rama: `staging/p0-security`  
Estado: runtime y pruebas escritos; CI pendiente.

## Cambios

- `TheOddsApiClient.sports()` deja de devolver `None` para falta de clave, fallos HTTP/JSON o errores de transporte.
- Usa `Base.get_typed()`, compartido con la migración API-Football.
- Mapeo de errores:
  - clave ausente y HTTP 401/403 → `ProviderConfigurationError`;
  - timeout/conexión/429/5xx → `ProviderTransportError`;
  - otros 4xx, JSON inválido, payload API con errores o catálogo no-lista → `ProviderResponseError`;
  - presupuesto/indisponibilidad de solicitud → `ProviderUnavailable`.
- Un catálogo válido vacío sigue devolviendo `data=[]`; no se confunde con un error.
- El método `spreads()` queda legacy, sin migrar porque no se encontró como ruta productiva de cuotas en el pipeline. El pipeline principal obtiene cuotas desde `ProviderRegistry.call("odds", ...)`.
- `Data._events()` propaga fallos de descubrimiento de catálogo y no los convierte en lista vacía / ausencia de eventos.

## Reconciliación del CI anterior

El run `53182552245` del SHA `8744ac89aed7a52a8bae56a1942e9db79e4dc280` terminó con 1068 passed y 6 failed:
- Una prueba esperaba que un error inesperado del resolver se convirtiera en resultado inactivo. Se actualizó para afirmar propagación, acorde con el contrato tipado.
- Cinco pruebas del ledger fallaban al importar `settings.redis_url` como atributo de módulo. Se corrigió `backend/app/cache.py` para importar explícitamente el objeto `settings` desde `config.settings`, robusteciendo el uso del paquete bajo el namespace `wl_app` que crea el ledger.

## Pruebas añadidas

En `backend/tests/test_legacy_http_clients.py`:
- catálogo vacío válido;
- clave ausente;
- transporte;
- credenciales rechazadas;
- JSON inválido;
- forma de catálogo inválida;
- presupuesto agotado;
- propagación desde `Data._events()`.

Todas las pruebas usan respuestas y clientes falsos. No se hacen peticiones reales, ni se consumen créditos.

## Guardrails

No se modificaron los métodos de cuotas productivos del registry, `spreads()`, proveedores externos, Cloudflare, frontend, stakes, calibración operativa, migraciones, `main`, merge o despliegue. No hubo backfills ni gasto de créditos.
