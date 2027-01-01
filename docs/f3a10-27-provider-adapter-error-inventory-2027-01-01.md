# F3a.10.27 — inventario de excepciones por adaptador

Fecha: 2027-01-01
Rama: `staging/p0-security`

## Alcance

Inventario estático de los proveedores registrados por `backend/app/providers/__init__.py` y sus caminos de error. No se ejecutaron llamadas de salud ni peticiones reales; no se consumió presupuesto.

## Adaptadores registrados

| Categoría | Adaptador | Camino de fallo observado | Nota |
|---|---|---|---|
| Odds | `TheOddsApi` | `HttpClient` convierte fallos HTTP/transporte en `SourceError`; presupuesto agotado también `SourceError` | Usa cuotas; no probar ni reservar créditos |
| Odds | `OddsApiIo` | `HttpClient` -> `SourceError`; normalización captura errores de forma de evento y devuelve `[]` | El esquema de mercados está marcado no verificado; eventos sin mercados no son cuotas utilizables |
| Stats SOC | `ApiFootballStats` | Delegación a `ApiFootball`; el cliente de ingesta usa `SourceError` para falta de clave/HTTP | La normalización devuelve el resultado delegado |
| Stats SOC | `OpenFootStats` | Lanza `SourceError` deliberadamente | Adaptador stub, endpoints pendientes |
| Stats | `SportsDataIOStats` | Lanza `SourceError` deliberadamente | Adaptador stub, mapeo pendiente |
| Stats NHL | `NhlApi` | `HttpClient` -> `SourceError`; errores de esquema pueden emerger en normalización | API comunitaria no oficial según el docstring |
| Injuries | `RotoWire` | `HttpClient` -> `SourceError`; ruta NFL/MLB ausente también `SourceError` | Las rutas NFL/MLB están configuradas externamente y no verificadas |
| Injuries SOC | `ApiFootballInjuryProvider` | Delegación a `ApiFootballInjuries` | Usa cliente de ingesta |
| Injuries | `SportsDataIOInjuries` | Lanza `SourceError` deliberadamente | Adaptador stub |
| Injuries | `FileInjuryProvider` | Lanza `SourceError` cuando el archivo local está vacío | Vacío no significa ausencia confirmada de lesionados |
| Weather | `OpenMeteoProvider` | Delegación a `OpenMeteo`; errores de transporte/datos se convierten en `SourceError` | Primario |
| Weather | `OpenWeatherMap` | `HttpClient` -> `SourceError`; falta de forecast/rango también `SourceError` | Respaldo |
| News | `NewsApiProvider` | Delegación a `NewsApi`; falta de clave/HTTP -> `SourceError` | Respuesta se devuelve normalizada por cliente |

## Hallazgos transversales

1. Los adaptadores basados en `HttpClient` tienen una señal relativamente consistente (`SourceError`), aunque la clase agrupa timeout, HTTP, clave y datos inválidos.
2. `BaseProvider.get()` ejecuta `normalize(fetch())` sin traducir excepciones. Un `KeyError`, `TypeError` o error inesperado del normalizador puede alcanzar `ProviderRegistry.call()`, cuyo `except Exception` actual lo registra como fallo de proveedor y hace failover.
3. `ProviderRegistry.call()` solo distingue expresamente `SQLAlchemyError`; otros errores internos de programación pueden quedar ocultos detrás del fallback.
4. `ProviderRegistry.health()` captura `Exception` y convierte el resultado en `ok=False`. Es una interfaz diagnóstica separada del pipeline, pero también pierde la diferencia entre indisponibilidad externa y bug del health check.
5. Los clientes async legacy en `providers/http_clients.py` no comparten el contrato: convierten status HTTP no-200, excepción de transporte, JSON inválido, payload con `errors` y presupuesto no disponible en `None`. Los callers no pueden saber la causa.
6. `Data._events()` usa el registry de cuotas. Un `SourceError` terminal sube a `run_pipeline()`, donde la captura general lo convierte en fallo de fixture y omite el fixture. No se ha decidido si cuotas ausentes deben degradar a cálculo sin odds, impedir solo stake o impedir la predicción completa.
7. Clima se consulta en `process()` cuando el partido es exterior. Un fallo de la ruta legacy puede devolver `None` o quedar como error general de fixture según el cliente; el tratamiento no está unificado.
8. Los stubs de OpenFoot y SportsDataIO fallan explícitamente con `SourceError`; no deben considerarse proveedores funcionales por el mero hecho de estar registrados.

## Propuesta de política para el diseño siguiente

No cambiar todavía el runtime. El diseño debe decidir, al menos, estas clases semánticas:

- `ProviderUnavailable`: proveedor no configurado, cuota agotada o sin caché disponible.
- `ProviderTransportError`: timeout, conexión, 429 o 5xx; permite fallback dentro del registry.
- `ProviderResponseError`: respuesta HTTP/JSON/esquema inválida; permite fallback y deja evidencia/log estructurado.
- `ProviderConfigurationError`: ruta/clave/configuración incorrecta; no debe reintentarse por fixture.
- `ProviderAdapterBug` (o error inesperado no traducido): debe propagarse, no convertirse en fallo ordinario de proveedor.
- `PersistenceError`: error SQL/cache/estado interno; debe propagarse y detener el batch.
- `OptionalDataUnavailable`: solo para inputs declarados opcionales; degradación controlada y explícita, nunca para xG/evidencia crítica.

La implementación debe preservar compatibilidad con `SourceError` y definir el mapa por categoría/dato (odds, weather, injuries, news, xG/stats) antes de modificar callers. No inferir que una fuente vacía equivale a cero lesiones, cero xG o ausencia de mercado.

## Siguiente paso

F3a.10.28: redactar un contrato de excepción pequeño y explícito, acordar el mapa de fallback/degradación por categoría y añadir pruebas primero para:
- normalizador con bug inesperado: no debe ocultarse como fallo de proveedor;
- error de transporte conocido: sí permite pasar al proveedor siguiente;
- agotamiento de presupuesto: no dispara otra reserva ni se trata como error de programación;
- falta de datos opcionales vs. evidencia crítica: comportamiento distinto y observable;
- error de persistencia: se propaga sin failover a otro proveedor.

No crear pruebas que llamen a servicios externos ni consumir créditos.

## Guardrails

Sin llamadas a proveedores, sin health checks reales, sin gasto ni backfills. Sin cambios en main, frontend, Cloudflare, producción, calibradores o stakes. No merge ni deploy.
