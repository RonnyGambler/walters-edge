# Diseño de persistencia append-only de observaciones de cuotas

Fecha: 31-12-2026  
Estado: diseño + escritor Gate D implementado en staging; migración no aplicada y sin integración runtime.  
Rama: staging/p0-security.

## 1. Objetivo

Conservar cada observación de mercado/bookmaker como hecho histórico inmutable, de modo que una predicción pueda demostrar qué snapshot, selección, línea y precio utilizó en su cutoff. La tabla actual OddsSnap es una proyección mutable agregada y única por (match_id, market); no puede cumplir ese papel histórico.

Esta propuesta no convierte las observaciones en cuotas disponibles para apostar, no activa Top5 y no cambia el significado de Prediction, OddsSnap ni de los mercados agregados legacy.

## 2. Hallazgos de baseline

- OddsObservation conserva provider/event, bookmaker key/title, market, period, outcome, line, decimal odds, observed_at, received_at, raw_payload_hash y normalizer_version.
- OddsApi._normalize calcula SHA-256 sobre el fragmento completo bookmaker+market. Por ello los outcomes de un mismo fragmento comparten hash y timestamp.
- received_at se crea una vez por respuesta normalizada; no es identificador de snapshot y no debe formar parte de la clave de idempotencia.
- period=provider_default expresa falta de granularidad acreditada. No debe reinterpretarse como full-game.
- OddsSnap solo guarda el último agregado por partido/mercado. Top5 todavía lee ese agregado y copia probabilidades/edge desde Prediction; no hay vínculo exacto con una observación individual.
- observation_views.py construye mercados completos en memoria bajo reglas same-book/same-snapshot, pero no persiste ni integra esos resultados.

## 3. Modelo propuesto

Separar snapshot de sus outcomes.

### 3.1 odds_market_snapshots

| Campo | Tipo conceptual | Regla |
|---|---|---|
| id | bigint PK | Identidad interna estable |
| provider | varchar | No vacío |
| provider_event_id | varchar | ID original del proveedor, no ID interno Match |
| bookmaker_key | varchar NOT NULL | Obligatorio en el ledger canónico; sin identidad va a cuarentena |
| bookmaker_title | varchar nullable | Descriptivo, no identidad |
| market_key | varchar | Clave canónica controlada |
| period | varchar | Valor explícito; provider_default permitido |
| observed_at | timestamptz | Timestamp del mercado del proveedor |
| received_at | timestamptz | Primera recepción local |
| raw_payload_hash | char(64) | SHA-256 del fragmento bookmaker+market |
| normalizer_version | varchar | Versión del contrato de normalización |
| created_at | timestamptz | Auditoría de inserción |

Restricción única de idempotencia propuesta:
(provider, provider_event_id, bookmaker_key, market_key, period, observed_at, raw_payload_hash, normalizer_version).

Si el proveedor no ofrece bookmaker key, conservar esa respuesta fuera del ledger canónico de snapshots identificados, en cuarentena/telemetría o tabla de ingestión separada. No colapsar varios bookmakers desconocidos bajo una identidad ficticia ni permitir que completen un mercado ejecutable. bookmaker_key es NOT NULL en odds_market_snapshots, evitando que NULL debilite la unicidad en PostgreSQL.

### 3.2 odds_observations

| Campo | Tipo conceptual | Regla |
|---|---|---|
| id | bigint PK | Identidad interna |
| snapshot_id | FK | Referencia al snapshot padre |
| outcome_key | varchar | Clave canónica home/draw/away/over/under u otra documentada |
| outcome_name | varchar | Nombre original |
| line | numeric nullable | Línea exacta del outcome |
| line_key | varchar | Representación canónica para unicidad, incluyendo marcador explícito de NULL |
| odds_decimal | numeric | Finita y estrictamente mayor que 1 |
| observation_fingerprint | char(64) | Hash determinista de snapshot identity + outcome + line + odds + normalizer |
| created_at | timestamptz | Auditoría de inserción |

Restricciones:
- UNIQUE (snapshot_id, observation_fingerprint).
- UNIQUE (snapshot_id, outcome_key, line_key) para impedir outcomes duplicados dentro del mismo snapshot.
- CHECK de precio decimal > 1; validación de line finita en aplicación/DB según dialecto.
- FK restrictiva: snapshots referenciados por observaciones no se borran en cascada.
- Índices por (provider_event_id, market_key, observed_at), (bookmaker_key, market_key, observed_at) y snapshot_id.

El fingerprint permite idempotencia incluso con line=NULL y evita depender de la semántica de UNIQUE respecto a NULL del motor SQL. received_at queda fuera del fingerprint para que repetir el mismo payload no duplique hechos.

## 4. Semántica append-only e idempotencia

1. Ingestión valida envelope, timestamps, precio, market/outcome y hash antes de abrir escritura.
2. Se inserta snapshot con ON CONFLICT DO NOTHING sobre la clave de idempotencia; se recupera el snapshot ya existente si hay conflicto.
3. Se insertan outcomes por fingerprint, también idempotentemente.
4. Si el mismo snapshot key reaparece con el mismo hash, no se modifica received_at ni se actualiza el registro anterior.
5. Un payload distinto genera otro snapshot, incluso si solo cambió un precio. Nunca se actualiza el snapshot viejo.
6. Correcciones tardías con observed_at anterior se conservan como observaciones históricas; no se insertan como si fueran actuales.
7. Las lecturas de vigente seleccionan snapshot con cutoff explícito, observed_at <= cutoff, TTL y reglas de mercado; nunca se usa una observación recibida después del cutoff para reconstruir información disponible antes.
8. Ningún UPDATE/DELETE ordinario sobre tablas de observaciones. Correcciones administrativas requieren procedimiento auditado separado y no destructivo; preferir insertar nueva observación/estado de invalidación referenciado.

## 5. Mercado completo y ejecutabilidad

Un snapshot no se considera ejecutable solo por existir. La capa de lectura aplica el contrato de observation_views.py:
- H2H 1X2: Home+Draw+Away del mismo snapshot.
- Spread: Home+Away del mismo snapshot y líneas opuestas compatibles.
- Totals: Over+Under del mismo snapshot y misma línea.
- Identidad bookmaker no vacía, periodo explícito, timestamps válidos, precios >1, no duplicados.
- Si el proveedor no acredita periodo, provider_default se conserva como tal y no se compara con periodos semánticos diferentes.
- Mercados agregados multi-book permanecen consensus, no executable.

No completar outcomes de snapshots diferentes ni combinar la mejor cuota Home de una casa con Away/Draw de otra y etiquetar el resultado como un mercado ejecutable.

## 6. Enlace futuro con Prediction

No añadir todavía una FK desde Prediction hasta la nueva tabla. Primero definir contrato de selección de cuota y validar mapping Match↔provider event. En la siguiente fase, una predicción debería guardar:
- odds_snapshot_id y, cuando aplique, odds_observation_id;
- selection_key, market_key, period, line;
- odds_decimal_used, odds_observed_at, odds_received_at;
- prediction_cutoff_at, provider_event_id, bookmaker_key;
- engine_version y versión del contrato de pricing.

El registro debe demostrar que la cuota seleccionada pertenece al mismo evento/mercado/periodo/selección/línea y que estaba disponible antes del cutoff. No basta con almacenar un OddsSnap.id mutable ni copiar implied_prob/edge de Prediction mientras el precio proviene de otro snapshot.

## 7. Separación de proyecciones

- OddsSnap puede continuar como proyección legacy/consenso para compatibilidad, claramente etiquetada y sin autoridad de ejecución.
- La tabla append-only será el ledger de observaciones, no la fuente directa de Top5 hasta completar enlace y validaciones.
- La vista ejecutable se deriva desde snapshots individuales; no se persiste como verdad duplicada en primera fase.
- Una vista consenso separada podrá calcular agregados por mercado y ventana, conservando coverage, número de casas y timestamp de cada fuente.

## 8. Retención, privacidad y coste

- No almacenar API keys, headers de autenticación ni payloads completos salvo aprobación/licencia explícita.
- Hash y campos normalizados son suficientes para trazabilidad inicial; el payload bruto puede quedar fuera para minimizar riesgo de redistribución y almacenamiento.
- Retención debe respetar licencias del proveedor. No fijar TTL destructivo antes de revisar términos y necesidad de auditoría.
- Métricas de ingestión: snapshots recibidos, duplicados idempotentes, outcomes rechazados, mercados incompletos, bookmaker unknown, stale/future timestamps y fallos por proveedor.
- No iniciar backfill ni consumo adicional de créditos en esta implementación.

## 9. Plan de implementación por gates

**Gate A — contrato (esta ronda):** modelo relacional, clave idempotente, invariantes, política append-only y enlace Prediction documentados. Sin código de migración.

**Gate B — modelo ORM + tests offline:** implementar modelos aislados y tests de unicidad/fingerprint, NULL line, duplicados, snapshots distintos, rollback atómico, no overwrite y restricciones de mercado. Sin activar ingestión.

**Gate C — migración Alembic:** revisar cadena actual y añadir una única revisión lineal; probar upgrade desde DB vacía y schema staging de referencia. No ejecutar en producción.

**Gate D — escritor transaccional:** repositorio dedicado, inserción idempotente snapshot+outcomes en una transacción; fallo parcial revierte todo. Añadir métricas sin llamadas al proveedor.

**Gate E — shadow integration:** persistir solo respuestas ya obtenidas por ingestión autorizada, sin modificar OddsSnap/Top5. Comparar conteos y consistencia en offline/fixture sintético.

**Gate F — Prediction linkage:** solo tras resolver identidad del evento, cutoff, selección, línea y política de bookmaker. Cambios con pruebas de regresión y revisión separada.

**Gate G — consumers:** reemplazar consumo agregado de Top5 únicamente cuando evidencia, freshness, integridad y fallback abstencionista estén demostrados.

## 10. Riesgos abiertos

- El hash actual incluye el objeto bookmaker+market completo y puede cambiar por metadatos no relacionados con el precio. Se conserva como huella de payload, no como ID semántico eterno.
- provider_event_id aún requiere crosswalk inequívoco con Match; no adivinar por nombres/horario.
- El normalizador actual no acredita periodos específicos. No inferir full-game.
- El precio de mercado de consenso y el precio ejecutable individual son conceptos distintos.
- La observación individual no prueba disponibilidad real de ejecución ni liquidez; solo documenta lo reportado por el proveedor.
- La política de líneas alternate/Asian, overtime, push/void y settlement es específica de deporte/mercado y queda fuera de esta migración inicial.
- La protección append-only debe ser aplicada por permisos/trigger o capa de repositorio y probada; el nombre de la tabla no basta.

## 11. Estado de la ronda

Diseño documentado en staging/p0-security. No se añadieron modelos ORM, migraciones, tablas, escritores ni wiring runtime. No se modificó Prediction, OddsSnap, Top5, main ni infraestructura. Tests de persistencia todavía no escritos/ejecutados. No hubo provider calls, backfills ni créditos.


## 12. Gate B — ORM y contrato relacional implementados (31-12-2026)

**Implementación en staging:**
- Se añadieron `OddsMarketSnapshot` y `PersistedOddsObservation` a `backend/app/models.py`, registradas en el `Base.metadata` ya importado por `db.init_db` y Alembic.
- Snapshot: identidad única por provider/event/bookmaker/market/period/observed_at/raw hash/normalizer version; `bookmaker_key` obligatorio; índices de evento/mercado/tiempo y bookmaker/mercado/tiempo.
- Observation: FK restrictiva al snapshot, fingerprint único por snapshot, unicidad outcome+line_key, precio decimal >1 y línea numérica nullable. `line_key` es obligatorio y representa NULL mediante un sentinel explícito para no depender de diferencias SQL en unicidad de NULL.
- Se usa Numeric para línea y precio decimal, no Float.

**Pruebas offline escritas:** `backend/tests/test_odds_ledger_models.py` cubre clave idempotente, hash distinto como nuevo snapshot, separación de bookmakers, unicidad de línea NULL, líneas alternativas del mismo outcome y rollback de padre+hijo ante precio inválido.

**Inspección de compatibilidad:** ORM SQLAlchemy 2.0 declarativo; SQLite y PostgreSQL son dialectos contemplados por la aplicación y por las migraciones existentes. Alembic importa `app.models`, por lo que los modelos quedan registrados. La cadena actual incluye revisiones lineales `0001`–`0020`; la revisión `0020` ya implementa triggers append-only PostgreSQL/SQLite para otro ledger, patrón que debe reutilizarse y probarse en Gate C.

**Límites:** no se añadió migración de cuotas, triggers de inmutabilidad, writer, relación con Prediction, backfill ni wiring de ingestión/Top5. El ORM por sí solo no impide UPDATE/DELETE; la inmutabilidad efectiva sigue pendiente de Gate C/D. Las pruebas nuevas están escritas, no ejecutadas ni confirmadas por CI.


## 13. Gate C — migración y triggers append-only incorporados (31-12-2026)

Se añadió la revisión Alembic `0021_odds_append_only_storage.py`, con `down_revision = "0020"`. Crea las tablas de snapshots y observaciones con restricciones de identidad, hashes de 64 caracteres, precio decimal >1, fingerprint, unicidad outcome+line_key, FK RESTRICT e índices de consulta.

La migración crea triggers que rechazan UPDATE y DELETE en ambas tablas:
- PostgreSQL: función `wolfedge_reject_odds_history_mutation()` y trigger por tabla.
- SQLite: cuatro triggers BEFORE UPDATE/DELETE.

El downgrade elimina triggers, función y tablas. No se ejecutó la migración contra ninguna base de datos real.

**Pruebas escritas:**
- SQLite: aplicación real de la función upgrade vía Alembic Operations, tablas/índices/cuatro triggers, rechazo de UPDATE/DELETE sobre ambas tablas y downgrade.
- PostgreSQL: integración opcional que verifica UPDATE/DELETE de ambas tablas usando transacción revertida; se omite si el motor configurado no es PostgreSQL.
- Se alinearon checks de longitud SHA256 del ORM y la migración; helper de pruebas usa fingerprints SHA256 válidos.

**Validación:** las pruebas se han escrito, pero no ejecutado localmente ni confirmado por CI. No afirmar migración aplicada o triggers activos en una base de datos compartida. El writer transaccional sigue pendiente de Gate D.


## 14. Gate D — escritor transaccional implementado (31-12-2026)

Se añadió `backend/app/providers/odds/persistence.py` con `persist_executable_market(session, market)`. El escritor:
- Rechaza identidad incompleta, bookmaker desconocido, timestamps naive, hash inválido, precios no decimales >1, líneas inválidas, outcomes vacíos y duplicados.
- Usa la identidad única del snapshot de Gate B/C; `received_at` no forma parte de la idempotencia.
- Inserta snapshot y todos sus outcomes bajo SAVEPOINT; un fallo de inserción de hijos revierte el lote del escritor.
- Recupera el snapshot existente tras conflicto de unicidad concurrente; si la fila existente no tiene hijos o el conjunto de observaciones difiere, falla cerrado.
- Calcula fingerprint SHA-256 determinista por identidad + outcome + línea + precio.
- No actualiza ni elimina historia y deja commit/rollback de la transacción exterior al llamador.

**Pruebas iniciales:** `backend/tests/test_odds_persistence_writer.py` cubría siete escenarios, sin ejecución.

### 14.1. Verificación adicional Gate D (31-12-2026)

Se reforzó la validación del hash para rechazar tipos no string antes de medir su longitud. Se añadieron dos pruebas SQLite: rechazo de hash no textual y fallo SQL forzado en inserción de hijos mediante trigger, comprobando que el SAVEPOINT revierte también el snapshot padre. El archivo offline contiene ahora nueve pruebas.

Se añadió `backend/tests/test_odds_persistence_postgres.py`: prueba de concurrencia con dos sesiones/hilos intentando persistir la misma identidad. Crea un schema PostgreSQL temporal, verifica que ambas llamadas obtienen el mismo snapshot y que queda un solo padre con tres hijos, y elimina el schema al terminar. Requiere PostgreSQL; no ejecuta migraciones ni escribe en tablas compartidas de la aplicación.

**Estado de validación:** 9 pruebas SQLite escritas + 1 prueba de integración PostgreSQL escrita. No ejecutadas en este entorno; no hay workflow ni status check confirmado para el SHA final. La prueba concurrente debe ejecutarse en CI con PostgreSQL para validar de verdad el camino de colisión.

**Límites restantes:** el writer sigue aislado y no está conectado al registry, ingestion, OddsSnap, Prediction ni Top5. La migración 0021 no se aplicó a ninguna base compartida. No se ha demostrado concurrencia real ni rollback en ejecución hasta que se ejecuten las pruebas.
