# WolfEdge — preservación de observaciones individuales de cuotas

Fecha: 2026-12-31  
Baseline: `61d681acf3af8335e237e7662e02372d5cf9edfd`  
Estado: auditoría estática y diseño aditivo; sin cambios de runtime ni schema.

## 1. Hallazgo confirmado

`backend/app/ingest/odds_api.py::OddsApi._normalize` recorre bookmaker → market → outcomes, pero reduce cada observación a tuplas y después agrega por mercado:

- Spread: elige línea mediana y promedia precios de filas coincidentes; pierde la relación entre precio y bookmaker.
- Totals: mismo patrón para Over/Under.
- H2H: toma máximos independientes de Home/Away/Draw. Pueden proceder de casas distintas y no constituyen un trío ejecutable en un book.
- El timestamp agregado es el más antiguo, sin conservar el timestamp individual por outcome.
- Se descartan bookmaker key/title, filas outcome, market update individual, raw hash y versión del normalizador.

`TheOddsApi.normalize` asigna además un único `NormalizedMatch.fetched_at` usando el reloj local. `NormalizedMatch` solo contiene mercados agregados. Registry cachea ese DTO; `pipeline.ingest_odds` persiste agregados en `OddsSnap`, que se actualiza in-place por `(match_id, market)`.

## 2. Consumidores confirmados

- `backend/app/providers/base.py::NormalizedMatch`: DTO común.
- `backend/app/providers/registry.py::_plain/_dec/_response_status`: validación y caché.
- `backend/app/providers/odds/the_odds_api.py::normalize`: construye DTO.
- `backend/app/providers/odds/odds_api_io.py::normalize`: solo calendario, markets vacío; no es fuente actual de cuotas.
- `backend/app/pipeline.py::ingest_odds`: consume dict/DTO y persiste mercados agregados.
- `backend/app/models.py::OddsSnap`: price_home/away/draw, line, best_home/away, n_books, fetched_at; sin bookmaker ni historial.
- `backend/app/views.py`: expone OddsSnap agregado.
- `backend/app/api/top5.py`: consume OddsSnap y selecciona precio por lado sin identidad de book/snapshot.

La extensión debe ser aditiva. Cambiar los campos actuales o sustituirlos por listas rompería consumidores legacy.

## 3. DTO aditivo recomendado (no implementado)

Mantener `NormalizedMatch.markets` intacto y añadir `observations: list[OddsObservation] = []`.

```python
@dataclass(frozen=True)
class OddsObservation:
    provider: str
    provider_event_id: str
    bookmaker_key: str | None
    bookmaker_title: str | None
    market_key: str
    period: str | None
    outcome_key: str
    outcome_name: str
    line: float | None
    odds_decimal: float
    observed_at: datetime
    received_at: datetime
    raw_payload_hash: str | None
    normalizer_version: str
```

Una fila equivale a un outcome observado en un bookmaker, market, period y line concretos. No combinar registros entre books, líneas, periodos o snapshots. Un bookmaker sin key conserva identidad desconocida; no se inventa un ID por similitud de nombre.

## 4. Reglas de agrupación

- Soccer 1X2: Home/Draw/Away deben compartir bookmaker, market, period y snapshot. Falta Draw = incomplete; nunca completar desde otra casa.
- Spread: conservar punto/línea de cada lado; el par solo es válido con signos opuestos compatibles y misma identidad temporal/book.
- Totals: Over/Under deben compartir línea, bookmaker, market, period y snapshot.
- H2H no puede ensamblar máximos independientes de diferentes bookmakers.
- `observed_at` procede del timestamp de mercado; `received_at` se registra al recibir respuesta. No son kickoff.
- Guardar raw hash sin secretos y versionar el normalizador.
- DTO/caché antiguos sin `observations` deben decodificar como lista vacía; no reconstruir datos perdidos.

## 5. Separación consenso vs ejecutable

Crear dos vistas derivadas distintas:

- `ConsensusMarketView`: método, books elegibles, línea/resumen, dispersión y timestamp. No es una cuota apostable.
- `ExecutableQuote`: bookmaker identificado, outcome, línea, periodo, precio decimal, timestamp y fuente, construido solo con observaciones coherentes de ese mismo book.

La agregación actual se trata como legacy consensus, nunca como precio ejecutable. Top5/Prediction no migran hasta que se pueda persistir y verificar la identidad exacta del snapshot.

## 6. Persistencia aplazada

No modificar `OddsSnap`, ORM ni migraciones todavía. Antes de schema hay que diseñar almacenamiento append-only, clave idempotente (provider/event/book/market/period/outcome/line/observed_at), hash/version, retries idénticos vs contradictorios, enlace exacto desde Prediction/ShadowPrediction, retención, migración forward-only, compatibilidad, rollback y pruebas PostgreSQL. No sobrescribir historial ni ledger.

## 7. Pruebas offline obligatorias antes del runtime

1. Dos books distintos siguen siendo dos observaciones; no se mezclan outcomes.
2. H2H con máximos de distintas casas nunca forma un trío ejecutable.
3. Spread con líneas distintas queda separado; lados incompatibles no forman par.
4. Totals Over/Under de distinta línea/periodo/snapshot no forman par.
5. 1X2 sin Draw o con Draw de otra casa se clasifica incomplete.
6. Home/Draw/Away del mismo book y snapshot forman mercado completo.
7. Timestamps por outcome se conservan; naive/futuro/stale se rechazan.
8. Cache miss/hit preserva tipo, campos, orden y timezone.
9. DTO histórico sin observations mantiene round-trip de campos antiguos.
10. Los agregados legacy mantienen compatibilidad y no se etiquetan como ejecutables.

Fixtures sintéticos, reloj inyectable, sin red ni créditos.

## 8. Siguiente orden

1. Completar inventario de serializers, API schemas, tests y usos de `NormalizedMatch.to_dict()`.
2. Añadir DTO aditivo y normalizador puro offline sin alterar agregación legacy.
3. Probar agrupación/no mezcla de bookmaker, line, period y snapshot.
4. Probar serialización/caché e historial antiguo.
5. Diseñar persistencia append-only en documento separado antes de schema.
6. Enlazar predicciones con observaciones exactas solo tras cerrar el contrato.

## 9. Verificación y límites

En baseline `61d681a...`, PR #6 está abierto, draft, no fusionado y mergeable=false. GitHub devolvió cero workflow runs (push y pull_request) y cero status checks. Tests no ejecutados localmente. Esta auditoría no es CI ni validación runtime.

No se modificó main; no hubo merge/deploy, llamadas a proveedores, backfills, gasto de créditos, cambios de schema/migración, activación de modelos/calibradores/stakes ni cambios Cloudflare. Cloudflare sigue siendo migración futura.


## 10. Implementación aditiva inicial (31-12-2026)

En commits de `staging/p0-security` se añadió `OddsObservation` como dataclass inmutable y `NormalizedMatch.observations` como lista opcional por defecto vacía. `OddsApi._normalize` conserva una fila por outcome válido, con bookmaker key/title, provider/event, market, outcome, line, precio decimal, timestamp del mercado, timestamp de recepción, SHA-256 del fragmento bookmaker/market y versión del normalizador. El periodo queda como `provider_default` porque la respuesta normalizada no acredita una segmentación explícita; no se infiere full game.

El adaptador TheOddsApi convierte las filas a DTOs tipados. Registry/cache reconstruye el DTO anidado y valida campos, precio y timestamps. Se mantienen los mercados agregados actuales; la observación no se usa todavía para construir Candidate, Prediction, OddsSnap ni stake.

Tests offline añadidos:
- `backend/tests/test_odds_observations.py`: separación de dos books y sus outcomes, preservación de líneas spread/totals, timestamps/hash y DTO tipado.
- `backend/tests/test_v2.py`: round-trip de observaciones tipadas por caché.

**Límites conocidos:** no hay persistencia append-only; el historial sigue limitado a la respuesta/cache vigente. No se ha añadido identificador de snapshot separado del hash; no hay validación de agrupación de mercado ejecutable ni resolución de reglas/periodo. Los campos legacy agregados siguen potencialmente mezclando casas. Top5 y Prediction continúan consumiendo OddsSnap agregado. No se afirma que haya una cuota ejecutable.

**Validación:** cambios de código y tests comprometidos, pero no ejecutados localmente. Esperar CI para el SHA exacto antes de declarar tests aprobados. Sin schema/migraciones, provider calls, backfills, gasto de créditos, modelos, stakes, main, merge, deploy o Cloudflare.


La suite offline inicial quedó ampliada a **7 casos nuevos**: cuatro en `test_odds_observations.py` y tres en `test_v2.py` (round-trip de cache, compatibilidad DTO histórico y rechazo de timestamp futuro). Son pruebas escritas, todavía no ejecutadas en CI.


## 11. Vistas ejecutables por bookmaker/snapshot — implementación pura (31-12-2026)

Se añadió `backend/app/providers/odds/observation_views.py` sin modificar los consumidores legacy. `build_executable_markets` agrupa por provider, event, bookmaker key, market canónico, period, raw payload hash, observed_at, received_at y normalizer version. Solo produce un `ExecutableMarket` si el grupo contiene todos los outcomes requeridos y coherentes:

- H2H: Home/Draw/Away completos en el mismo bookmaker y snapshot.
- Spread: Home/Away del mismo grupo, con líneas no nulas y opuestas dentro de tolerancia numérica.
- Totals: Over/Under del mismo grupo y con idéntica línea.
- Identidad bookmaker desconocida, outcome duplicado, grupo incompleto, línea incompatible o snapshots/timestamps distintos: no se construye mercado ejecutable.

La vista `ConsensusMarketView` y `legacy_consensus_view` etiquetan explícitamente los valores agregados heredados como `legacy_consensus` y `executable=False`. Esto no migra ni altera Top5, Prediction, OddsSnap, pipeline ni schema; tampoco persiste snapshots. El periodo sigue siendo `provider_default`, no se afirma que sea full-game.

**Pruebas offline añadidas:** `backend/tests/test_observation_views.py`, ocho casos: H2H completo, Draw de otro book, hash/timestamp distinto, spread con líneas incompatibles, totals con periodo distinto, identidad desconocida, outcome duplicado y etiqueta consensus-only.

**Validación:** pruebas escritas, no ejecutadas localmente ni confirmadas por CI en este corte. Las vistas son helpers puros; todavía no hay wiring a runtime/Top5 ni persistencia append-only. No hay evidencia de precio ejecutable consumido por una apuesta.


### 12. Mapping explícito de outcomes con nombres de equipos

Revisión posterior detectó que The Odds API normaliza Home/Away como nombres reales de equipo (por ejemplo, el nombre del club), no como las etiquetas literales home/away. El helper ahora acepta home_name y away_name del fixture para mapear esos nombres a outcomes canónicos; no adivina la orientación usando similitud ni orden. Sin mapping explícito, un outcome con nombre de equipo no completa mercado ejecutable. Se añadió un noveno test para comprobar el rechazo sin mapping y la aceptación con mapping exacto. Esto sigue siendo helper puro: aún no está conectado al crosswalk Match↔provider_event.
