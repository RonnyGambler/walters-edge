# F3a.10.28 — diseño de taxonomía tipada para fallos de proveedores

Fecha: 2027-01-01
Estado: aprobado e implementado en staging/p0-security; pendiente CI del SHA final
Rama objetivo: staging/p0-security

## Intención
Evitar que un error interno del adaptador se convierta silenciosamente en fallback de proveedor o fixture omitido, manteniendo fallback controlado ante fallos externos conocidos. El diseño se limita a la capa de proveedores y a la frontera de captura de run_pipeline().

## Estado actual comprobado
- SourceError se define en backend/app/ingest/base.py y representa transporte, HTTP, respuesta inválida, configuración/falta de clave y otras indisponibilidades.
- BaseProvider.get() ejecuta normalize(fetch()) sin traducción de excepciones.
- ProviderRegistry.call() captura Exception alrededor de throttle, fetch, normalización y validación. Salva expresamente SQLAlchemyError, pero un bug de normalizador puede convertirse en failover.
- Las escrituras de health/cache están fuera de ese try y sus fallos se propagan. Esa frontera es correcta y debe conservarse.
- run_pipeline() captura Exception por fixture, salvo SQLAlchemyError; un SourceError terminal y un bug no SQL pueden acabar como pipeline_fixture_failed.
- ProviderRegistry.health() captura excepciones para devolver ok=False; debe seguir diferenciada de la política de ejecución.
- Los clientes legacy en providers/http_clients.py devuelven None para varios fallos distintos. No se propone migrarlos en el primer cambio sin inventario de callers.

## Alternativas
### A. Catch mínimo
Cambiar el registry para capturar solo SourceError y propagar todo lo demás. Es simple, pero puede romper proveedores que actualmente lanzan excepciones de transporte no traducidas.

### B. Taxonomía tipada compatible (recomendada)
Mantener SourceError como base compatible y añadir subclases semánticas:
- ProviderTransportError: timeout, conexión, 429/5xx; fallback permitido.
- ProviderResponseError: HTTP/JSON/esquema inválido; fallback permitido.
- ProviderUnavailable: no configurado, cuota agotada, sin proveedor/caché vigente; resultado terminal tipado.
- ProviderConfigurationError: ruta/clave/configuración inválida; no reintentar dentro del fixture.
- ProviderAdapterError: fallo esperado explícito del adaptador que puede ser recuperable solo si está marcado como tal.
- Los errores inesperados de código/normalización no se envuelven: propagan como bug.
- Los errores de persistencia (SQLAlchemy y almacenamiento de cache/health) siguen propagándose.
Ventaja: preserva compatibilidad de catches SourceError y distingue causas. Coste: exige traducir con cuidado los puntos de origen y definir qué categorías permiten fallback.

### C. Envolver toda excepción en un error de proveedor
Mantiene el failover tolerante, pero oculta bugs internos y hace imposible distinguir respuesta externa de defecto del adaptador. Rechazada.

## Diseño propuesto
1. Añadir subclases de SourceError en backend/app/ingest/base.py; SourceError sigue existiendo y captura todas las subclases.
2. Traducir solo fallos conocidos en HttpClient.get(): errores de transporte httpx/timeout y HTTP 429/5xx a ProviderTransportError; HTTP 4xx no reintentable y JSON inválido a ProviderResponseError o ProviderConfigurationError según evidencia. No inferir falta de clave a partir de 401/403 genérico sin código documentado.
3. Mantener el catch de fallback en ProviderRegistry.call() limitado a subclases declaradas como recuperables. No capturar Exception de normalizadores.
4. El error terminal sin proveedor disponible ni caché vigente será ProviderUnavailable y mantendrá detalle de proveedores fallidos.
5. En run_pipeline(), ProviderUnavailable no debe confundirse con bug ni error SQL. Antes de decidir si un fixture puede continuar sin cuotas, se requiere mapa explícito por categoría de dato: odds, weather, injuries, news y stats/xG. Este primer cambio no convierte automáticamente ausencia de cuotas en abstención o predicción sin mercado.
6. No cambiar todavía los clientes async legacy que devuelven None; documentar su frontera y migrarlos caller por caller con tests.
7. Mantener health() como diagnóstico best-effort, con logging de categoría tipada, sin afectar pipeline.

## Política de datos
- Odds/mercado: sin fuente válida, no presentar como mercado observado. Mantener estado ausente/abstención; no fabricar cuotas.
- Stats/xG SOC: evidencia crítica para la vía shadow SOC actual; si no está disponible, no completar ni calibrar el registro.
- Weather: opcional según fixture/contexto; ausencia puede ser missing, nunca valor cero sintético.
- Injuries/news: ausencia de fuente no significa sin lesionados ni sin noticias; registrar como no disponible.
- Persistencia: siempre propagar; nunca probar otro proveedor para recuperarse de fallo de base de datos/cache.
La traducción de ProviderUnavailable a comportamiento de fixture debe ser un cambio separado y específico por categoría, después de revisar consumidores.

## Pruebas requeridas antes de runtime
1. Error de transporte tipado en proveedor primario → fallback al secundario.
2. Respuesta JSON/esquema inválido tipada → fallback según política.
3. Error inesperado del normalizador → se propaga; no llama al secundario.
4. Error de persistencia de cache/health → se propaga; no llama al secundario.
5. Sin proveedores configurados/caché usable → ProviderUnavailable tipado.
6. Compatibilidad: except SourceError captura todas las subclases.
7. run_pipeline(): ProviderUnavailable no se clasifica como error ordinario de fixture sin política de datos aprobada.

## No objetivos
No modificar stake, probabilidad, calibración, motores deportivos, identidad de equipos, modelos ORM, migraciones, frontend, scheduler ni APIs externas. No hacer health checks reales, backfills ni consumo de créditos. No desplegar, fusionar PR ni tocar main/Cloudflare.

## Secuencia de implementación (tras aprobación)
- Paso 1: tests unitarios de jerarquía y fallback con providers fake y cache in-memory.
- Paso 2: añadir subclases y traducción mínima de HttpClient.
- Paso 3: estrechar catch de ProviderRegistry; asegurar que fallos de persistencia siguen propagándose.
- Paso 4: definir y testear excepción terminal.
- Paso 5: actualizar documentación y ejecutar suite completa en CI sobre SHA exacto.

## Criterio de aceptación
Los fallos externos conocidos pueden activar fallback; los bugs inesperados y fallos de persistencia se propagan; los callers legacy siguen pudiendo capturar SourceError; la falta de datos no se convierte en observación inventada. Ningún proveedor real se invoca en pruebas.

## Implementación F3a.10.28
Aprobación del usuario: 2027-01-01.

Cambios realizados:
- `SourceError` conserva su nombre y pasa a ser la base compatible de la jerarquía.
- Añadidas `ProviderTransportError`, `ProviderResponseError`, `ProviderUnavailable`, `ProviderConfigurationError` y `ProviderAdapterError`.
- `HttpClient.get()` traduce únicamente fallos de transporte httpx y estados 429/5xx a `ProviderTransportError`; 4xx y JSON inválido se tipan como `ProviderResponseError`. Se elimina el catch genérico de excepciones inesperadas.
- `ProviderRegistry.call()` hace fallback solo para `SourceError` recuperables. Los bugs inesperados del adaptador/normalizador y los errores no recuperables se propagan. Los fallos de escritura de health/cache permanecen fuera del catch.
- El agotamiento de proveedores/caché produce `ProviderUnavailable`.
- `run_pipeline()` propaga `ProviderUnavailable` en vez de registrarlo como fallo ordinario de fixture.
- Los clientes async legacy que devuelven `None` no se migraron en este bloque.

Cobertura añadida en `backend/tests/test_v2.py`:
- fallback ante error de transporte y respuesta tipados;
- propagación de bug inesperado de normalizador sin llamar al secundario;
- configuración no recuperable sin failover;
- error terminal tipado cuando no hay proveedor;
- compatibilidad de subclases con `except SourceError`;
- traducción de HTTP 5xx y JSON inválido;
- propagación de `ProviderUnavailable` por `run_pipeline()`.
Se conservan las pruebas existentes de propagación de fallos de persistencia cache/health y fallback legacy.

No se ejecutaron proveedores reales ni se consumieron créditos. No se modificaron stakes, calibración, frontend, migraciones, Cloudflare, main ni despliegues.


### Corrección posterior al primer CI
El primer CI del commit de pruebas `374cf3af5f4ace2cf581d1a39bd75d3791672518` detectó que el test de propagación terminal no activaba el punto real de consulta de proveedor; el fake `Data` no participaba en `process()`. Resultado: 1 fallo y 1061 pruebas aprobadas.
Se corrigió el test para inyectar `ProviderUnavailable` en `app.engine.pipeline.process`, verificando directamente el límite de propagación de `run_pipeline()`. No se alteró el runtime para acomodar un test incorrecto.
Nuevo commit de pruebas: `0b33df292aea242534026d8dc83ce450feef4116`. CI de este SHA pendiente.
