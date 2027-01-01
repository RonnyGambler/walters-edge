# F3a.10.26 — auditoría de errores de proveedores y adaptadores

Fecha: 2027-01-01
Rama objetivo: `staging/p0-security`

## Objetivo

Distinguir fallos esperables de una fuente externa (sin cuota, timeout, respuesta inválida o ausencia de proveedor) de fallos internos/infraestructura que no deben convertirse silenciosamente en un fixture omitido.

Este bloque es de auditoría. No cambia runtime, contratos públicos, caché, proveedores ni política de gasto.

## Flujo observado

1. `HttpClient.get()` en `backend/app/ingest/base.py` convierte errores HTTP, timeouts y otros errores de transporte en `SourceError`. Los 4xx salvo 429 no se reintentan.
2. `BaseProvider` documenta que `fetch()` debe lanzar `SourceError` para timeout, 429, 5xx o clave ausente.
3. `ProviderRegistry.call()` captura `Exception` alrededor de `p.get()`, excepto `SQLAlchemyError`. Registra el proveedor como fallido e intenta el siguiente. Si no hay proveedor/caché utilizable, termina lanzando `SourceError`.
4. La escritura de estado/caché del registry está fuera del bloque que captura el error del proveedor; los errores de persistencia de caché/health se propagan, evitando convertirlos en un simple fallo de proveedor.
5. `backend/app/providers/http_clients.py::Base.get()` usa una política distinta: errores HTTP no-200, excepciones de red, JSON inválido y respuestas con `errors` devuelven `None`. El presupuesto agotado también puede devolver `None`. El caller no distingue la causa.
6. `Data._soc_sync()` solo rechaza por fixture errores de estructura/contenido `KeyError`, `TypeError` y `ValueError`; fallos fuera de esas clases se propagan.
7. `Data._events()` deja que `SourceError` final de `ProviderRegistry.call()` llegue a `run_pipeline()`.
8. `run_pipeline()` vuelve a capturar `Exception` por fixture y solo repropaga `SQLAlchemyError`. Por tanto, un `SourceError` terminal, un error inesperado del adaptador y un bug de programación no SQL pueden registrarse igual como `pipeline_fixture_failed` y omitir el fixture.

## Matriz de clasificación actual

| Clase / origen | Tratamiento actual | Riesgo |
|---|---|---|
| `SQLAlchemyError` | Propaga desde registry y pipeline | Bajo; batch se detiene |
| `SourceError` durante un proveedor | Registry intenta proveedor siguiente | Correcto como fallback, pero la clase es demasiado amplia |
| `SourceError` terminal sin proveedor/cache | Pipeline la captura como error ordinario de fixture | Puede ocultar indisponibilidad de datos como fallo aislado |
| Error inesperado en `BaseProvider.get()` / normalizer | Registry captura `Exception` y prueba otro proveedor | Puede ocultar bugs del adaptador |
| Timeout/HTTP/JSON en clientes async directos | `None` | Se pierde causa y severidad |
| Fallo de caché/health tras proveedor exitoso | Propaga desde registry | Correcto; es infraestructura |
| Fixture malformado en sync SOC | Log warning y continúa | Correcto para rechazo de datos individuales |
| Error inesperado de proceso/adaptador dentro de fixture | Pipeline lo captura y continúa | Puede ocultar defectos internos no SQL |

## Conclusiones

- La frontera SQLAlchemy mejoró en F3a.10.25, pero no constituye todavía una taxonomía general de fallos.
- `SourceError` mezcla transporte, respuesta inválida, clave/cuota y ausencia de proveedor/cache.
- Los clientes async directos ocultan la causa al devolver `None`; una respuesta ausente no permite distinguir fallo de red, respuesta no válida o presupuesto.
- `ProviderRegistry` necesita tolerar fallos conocidos de proveedor para hacer failover, pero no debería convertir cualquier excepción de programación/normalización en fallo recuperable.
- `run_pipeline` necesita una política explícita para datos opcionales (por ejemplo, clima/cuotas no disponibles), errores de fuente recuperables y defectos internos. No se debe asumir que todos los `SourceError` deben detener el batch ni que todos deben saltar un fixture.

## Opciones para el siguiente diseño

A. **Cambio mínimo:** limitar el catch del registry a `SourceError` y excepciones de transporte explícitamente enumeradas; propagar errores inesperados. Menor superficie, pero requiere comprobar todos los adaptadores existentes.

B. **Taxonomía tipada (recomendada):** introducir categorías explícitas para transporte/timeout, respuesta inválida, proveedor no disponible, presupuesto agotado y fallo de infraestructura. Definir qué categorías permiten fallback, degradación opcional, omisión de fixture o propagación al batch. Mantener compatibilidad con `SourceError` mediante herencia/normalización controlada.

C. **Mantener captura amplia:** conserva tolerancia máxima ante proveedores, pero sigue pudiendo ocultar bugs internos y no resuelve la ambigüedad de los clientes async.

Recomendación: B, pero no implementarla hasta cerrar el inventario de excepciones lanzadas por cada adaptador y fijar la política por tipo de dato. La política debe preservar los guardrails: sin gasto adicional, sin llamadas de prueba a proveedores y sin degradar silenciosamente evidencia requerida.

## Validación y alcance

- Archivos inspeccionados: `backend/app/ingest/base.py`, `backend/app/providers/base.py`, `backend/app/providers/registry.py`, `backend/app/providers/http_clients.py`, `backend/app/engine/pipeline.py`.
- No se ejecutaron proveedores, no se reservaron créditos, no hubo backfills ni llamadas externas.
- No se modificó código de runtime, schema, migraciones, modelos, calibración, stake, frontend, main ni Cloudflare.
- Esta auditoría no certifica la cobertura completa de cada proveedor concreto; el inventario por adaptador queda como tarea de F3a.10.27.
