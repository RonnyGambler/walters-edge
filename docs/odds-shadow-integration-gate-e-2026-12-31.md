# WolfEdge — Gate E: integración shadow de persistencia de cuotas

**Fecha:** 31 de diciembre de 2026  
**Estado:** implementación parcial en staging; helper aislado creado, CI de Gate E pendiente  
**Rama prevista:** `staging/p0-security`

## 1. Propósito y límites

Gate E conecta la salida ya normalizada de observaciones individuales con el ledger append-only únicamente para observabilidad y evaluación shadow. No cambia el precio ni la probabilidad que consumen Prediction, Top5 o Combinada.

Invariantes:
- El writer solo recibe `ExecutableMarket` producido por `build_executable_markets`.
- Nunca completar un mercado entre bookmakers, snapshots, periodos, timestamps o payload hashes distintos.
- Los agregados `NormalizedMatch.markets` permanecen como consenso legacy y nunca se persisten como precio ejecutable.
- No inferir bookmaker, provider event, periodo ni línea ausentes.
- Fallos de persistencia no deben convertir un proveedor fallido en saludable ni alterar el resultado legacy de ingestión.
- No efectuar llamadas adicionales al proveedor, backfills ni consumo de créditos.
- No conectar el ledger con Prediction, OddsSnap, Top5, Combinada, stake ni liquidación.

## 2. Punto de integración propuesto

Punto preferido: después de que el adapter entregue un `NormalizedMatch` con `observations` ya normalizadas y validadas, y antes de descartar la respuesta del proveedor.

Flujo:
1. Recibir el mismo resultado de proveedor que ya usa la ruta actual.
2. Construir mercados ejecutables con `build_executable_markets(observations, home_name, away_name)`.
3. Persistir cada mercado mediante `persist_executable_market(session, market)` dentro de una transacción explícita del llamador.
4. Registrar contadores agregados: mercados candidatos, persistidos nuevos, idempotentes, rechazados por incompletos y errores de persistencia.
5. Continuar la ruta legacy sin modificar su DTO agregado ni su resultado.
6. Mantener trazabilidad por provider/event/bookmaker/market/period/hash/version y snapshot ID.

No insertar escrituras dentro del normalizer puro ni dentro del cache serializer. La persistencia es un efecto de aplicación, separado de normalización y agrupación.

## 3. Activación segura

- Configuración explícita `odds_shadow_persistence_enabled`, por defecto `false`.
- Sin endpoint público para activar o cambiar la bandera.
- Sin activar en producción ni en un despliegue remoto durante Gate E.
- Los tests usan SQLite aislado y PostgreSQL CI con schema temporal.
- La primera integración solo se habilita en tests/invocaciones controladas; no hay backfill histórico.
- Si la bandera está desactivada, cero escrituras y comportamiento legacy idéntico.
- Si el writer falla, rollback de la transacción de shadow y telemetría del fallo; no degradar silenciosamente a datos ejecutables ni borrar el error.

## 4. Contrato transaccional y fallos

El llamador posee el commit/rollback externo. Una unidad de trabajo debe:
- incluir una respuesta/proveedor o lote acotado;
- usar SAVEPOINT por mercado cuando se requiera aislamiento de un mercado defectuoso;
- no dejar snapshots sin todas sus observaciones;
- conservar idempotencia de retries;
- no mutar snapshots existentes;
- no convertir conflictos de set de outcomes en updates;
- definir límite de tamaño y duración para que una respuesta grande no mantenga locks indefinidamente.

La política de error debe distinguir:
- mercado incompleto/no ejecutable: exclusión esperada con contador;
- identidad ausente/ambigua: cuarentena/telemetría, no escritura canónica;
- mismo snapshot y mismo set: idempotente;
- mismo snapshot con set diferente: conflicto, rollback y alerta;
- error DB/transitorio: rollback y error observable, sin cambiar la autoridad de precio.

## 5. Observabilidad y reconciliación

Métricas mínimas (sin etiquetas de alta cardinalidad):
- `odds_shadow_markets_seen_total`
- `odds_shadow_markets_executable_total`
- `odds_shadow_snapshots_created_total`
- `odds_shadow_snapshots_idempotent_total`
- `odds_shadow_markets_rejected_total{reason}`
- `odds_shadow_persistence_errors_total{reason}`
- duración de persistencia y tamaño de lote.

Los IDs de proveedor, evento, bookmaker y snapshot se conservan en logs estructurados con política de privacidad/retención; no usar IDs como labels de métricas. No guardar payloads crudos ni secretos sin revisión de licencia.

Reconciliación de control:
- número de mercados ejecutables calculados frente a snapshots nuevos + idempotentes + fallos;
- número de outcomes esperados frente a filas persistidas;
- duplicados de identidad y conflictos;
- snapshots tardíos separados por `observed_at` y `received_at`;
- evidencia de que la bandera desactivada produce cero escrituras.

## 6. Pruebas obligatorias de salida

1. Flag desactivada: cero escrituras y resultado legacy sin cambios.
2. Flag activada: solo mercados completos y same-book/same-snapshot persistidos.
3. Mercado incompleto/unknown bookmaker: no hay snapshot canónico.
4. Error en hijo: rollback del padre y todos los hijos.
5. Retry idéntico: un snapshot y un set de outcomes.
6. Payload nuevo: snapshot histórico nuevo; el anterior permanece inmutable.
7. Conflicto de outcomes bajo la misma identidad: falla cerrada.
8. Fallo de DB shadow: no altera el DTO/resultado legacy.
9. Cache hit/miss: el comportamiento y tipos normalizados permanecen equivalentes.
10. Prueba PostgreSQL de concurrencia e idempotencia.
11. Tests de migración SQLite/PostgreSQL; migración solo en DB efímera de CI.
12. Comprobación de cero llamadas a proveedor y cero modificaciones a Prediction/OddsSnap/Top5.

## 7. Criterios de salida de Gate E

Gate E solo se cierra cuando:
- Gate D tiene CI verde en SHA exacto, incluido PostgreSQL concurrency;
- el hook está aislado detrás de flag default-off;
- tests demuestran que flag-off no escribe y shadow no afecta consumidores legacy;
- se comprueba atomicidad/idempotencia y reconciliación de contadores;
- diff de runtime, schema y configuración revisado;
- CI completo verde para el SHA final;
- mapa maestro y PR describen exactamente lo validado.

No se aplica migración a ninguna DB compartida ni se despliega. La aplicación de migración a producción, habilitación de flag remota, backfill y conexión de consumidores requieren autorizaciones y gates separados.

## 8. Bloqueos y dependencias

- Gate D quedó validado por workflow #1224 (run 53016824882) sobre SHA `caca8b1eb1bffa3081b3454b5c7f7539b650a7f0`: CI success; PostgreSQL init, migraciones, ledger validation y backend/ledger tests (incluida concurrencia) completados.
- Falta una identidad verificada Match ↔ provider_event_id para vincular cuotas a fixtures de la aplicación.
- El periodo `provider_default` no prueba que el mercado sea full-game.
- La completitud de outcomes no demuestra disponibilidad real, límites ni liquidez.
- Los formatos de línea y liquidación requieren contratos específicos por deporte/mercado.
- No existe todavía autoridad demostrada de extremo a extremo entre snapshot, Prediction y Top5.

## 9. No objetivos

Gate E no:
- cambia el cálculo de probabilidades, edge, EV, confidence o stake;
- selecciona picks;
- afirma CLV o rentabilidad;
- activa modelos o calibradores;
- corrige el mapping de eventos por inferencia;
- migra a Cloudflare;
- habilita proveedores, backfills ni APIs pagadas.


## 10. Implementación parcial — 31-12-2026

- Añadida `backend/app/providers/odds/shadow_persistence.py` con `persist_normalized_match_shadow(session, normalized_match, enabled=None)` y resultado tipado de contadores. Usa la bandera `odds_shadow_persistence_enabled`, default `false`; procesa únicamente mercados completos creados por `build_executable_markets`; aísla cada mercado con SAVEPOINT; registra contadores agregados y errores estructurados.
- Añadida `odds_shadow_persistence_enabled: bool = False` en settings. No hay endpoint público para modificarla.
- Añadidos cuatro tests en `backend/tests/test_odds_shadow_persistence.py`: flag-off sin writes, aislamiento same-book/same-snapshot, retry idempotente y error DB shadow sin mutar DTO legacy.
- El helper **no está conectado** al ProviderRegistry, ingestión, cache, tasks, API ni consumidores. No se ha ejecutado una invocación contra datos reales. Esto es un adaptador opt-in listo para pruebas controladas, no una integración activa.
- Gate E queda parcial hasta CI verde en SHA final, revisión de logs/contadores y tests de cache hit/miss. No se ha aplicado migración a DB compartida ni se ha desplegado.


## 11. Paridad de caché — pruebas añadidas (31-12-2026)

- Añadido `backend/tests/test_odds_cache_observation_roundtrip.py` con dos pruebas: (1) respuesta fresca vs cache hit conserva `NormalizedMatch`, `OddsObservation`, todos los campos de observación y firma de agrupación ejecutable; (2) compatibilidad con DTO legacy cacheado sin campo `observations`, que se decodifica como lista vacía.
- CI #1229 (run `53017538985`) terminó `success`: 881 passed, 17 warnings, 14 subtests passed. El run validó Gate E inicial sobre SHA `1420af579d651edf0ff39390a859907d4f57d995`, no las dos pruebas de paridad añadidas después.
- CI #1230 (run `53018140395`) se encoló para el commit `556be7db740dfdca9c16c77183b1cefedc78d23f`; resultado pendiente. Gate E permanece parcial hasta ese resultado.
