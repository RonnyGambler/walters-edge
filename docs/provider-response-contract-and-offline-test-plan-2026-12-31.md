# WolfEdge — contrato de respuesta de proveedores y plan de pruebas offline
Fecha: 2026-12-31. Branch: staging/p0-security.
Estado: diseño propuesto; no conectado a runtime.

## 1. Objetivo
El registry debe distinguir respuesta utilizable, ausencia legítima, capacidad no soportada, respuesta incompleta/inválida y fallo técnico. HTTP 200 o lista no vacía no prueban que el proveedor haya satisfecho el mercado solicitado. Validación específica por categoría/mercado; no cambia motores SOC/NBA, modelos, stake, persistencia ni selección.

## 2. Estados canónicos
| Estado | Significado | ¿Fallback? | ¿Cachear? |
|---|---|---|---|
| ok | Datos válidos y utilizables para categoría y parámetros | No | Sí, TTL normal |
| empty | Consulta válida sin eventos/observaciones | No por defecto; política explícita | Solo TTL corto si se define |
| unsupported | Liga/mercado/periodo no soportado | Sí | No |
| incomplete | Datos presentes, faltan campos obligatorios | Sí | No |
| invalid | Identidad, odds, línea o tiempo contradictorios/inválidos | Sí | No |
| error | Timeout, 429, 5xx, auth o transporte | Sí | No |

Calendario sin mercados puede ser ok para fixtures, pero unsupported/incomplete para odds. empty no es error técnico ni debe causar reintentos ilimitados.

## 3. Envelope estable propuesto
```python
@dataclass(frozen=True)
class ProviderResponse:
    status: Literal["ok", "empty", "unsupported", "incomplete", "invalid", "error"]
    category: str
    provider: str
    contract_version: str
    normalizer_version: str
    requested: dict
    data: list[NormalizedMatch] | dict | None
    observed_at: datetime | None
    received_at: datetime
    warnings: tuple[str, ...] = ()
    error_code: str | None = None
```
received_at debe ser UTC timezone-aware; observed_at es el momento de observación de la fuente, no la hora de normalización. requested refleja mercados/periodo/ventana realmente solicitados. provider identifica origen; consenso requiere consensus_id explícito. No incluir secretos. Cache miss e hit devuelven el mismo DTO.

## 4. Invariantes de NormalizedMatch y mercado
### Identidad/tiempo
- event/provider ID y canonical fixture ID con estado de crosswalk explícito.
- sport, league, home, away y kickoff timezone-aware.
- provider, observed_at/fetched_at y received_at diferenciados.
- rechazar timestamps naive y observaciones futuras en snapshots pregame.
- similitud de nombres no basta para resolver identidad.

### Cotización
- market_type, period, outcome/participant explícito.
- línea numérica y unidad cuando corresponda; null solo en mercados sin línea.
- convención de signo documentada.
- odds_decimal finita y >1.
- bookmaker_id/name y timestamp por observación, o consensus_id explícito.
- raw payload hash y normalizer_version cuando estén disponibles.
- no mezclar máximos de books distintos como si fueran precio ejecutable de un book.
- no colapsar líneas alternativas: cada línea es observación separada.

### Completitud por mercado
- Soccer 1X2: home/draw/away coherentes en book, periodo y snapshot.
- Soccer totals/BTTS: outcomes requeridos, línea, unidad y periodo coincidentes.
- NBA spread: home/away en misma línea absoluta, periodo y bookmaker; signo inequívoco.
- NBA total: over/under en misma línea, periodo y bookmaker.
- No inferir draw, under, side o precio faltante de otro outcome.

## 5. Política del registry
1. Ordenar por prioridad y compatibilidad declarada.
2. Validar get() por categoría y parámetros solicitados.
3. Solo ok termina la cadena y se cachea con TTL normal.
4. empty se retorna explícitamente; fallback configurable por tarea.
5. unsupported/incomplete/invalid se registran y permiten probar el siguiente proveedor.
6. error permite fallback con código estable, sin filtrar secretos.
7. Caché almacena envelope validado/versionado y reconstruye el mismo DTO.
8. No usar stale fuera del TTL como respuesta actual.
9. Calendario no satisface petición de odds.
10. health_check de conectividad no prueba capacidad de servir el mercado.

## 6. Clave de caché
Usar JSON canónico UTF-8, orden estable y hash; namespace `wolfedge:provider-cache`, contract_version, normalizer_version, category, sport/league, markets, period, ventana/filtros y policy version si afecta. Excluir API keys. No concatenar k=value sin escape. Envelope lleva schema version; datos de versión desconocida se rechazan. No purgar historia ni tocar ledger.

## 7. Pruebas offline obligatorias
### Registry/fallback
- primario ok no invoca secundario y cachea.
- primario error/unsupported/incomplete/invalid prueba secundario.
- secundario ok se devuelve; si ambos fallan, cache vigente válida según versión/TTL.
- empty se distingue de error y respeta política explícita.
- proveedor sin credenciales se omite sin marcar fallo.
- health_check true no convierte respuesta de mercado vacía en ok.

### DTO/cache
- cache miss/hit mismo tipo, campos, valores y timezone.
- roundtrip de NormalizedMatch, líneas, outcomes, IDs y timestamps.
- payload corrupto o versión desconocida rechazado.
- parámetros con comas, iguales, Unicode, listas y dicts generan claves deterministas sin colisión por concatenación.
- cambio de contract/normalizer version produce namespace distinto.

### Mercados
- odds 1.0, negativas, NaN, Infinity, bool y strings malformados rechazados.
- timestamp naive/futuro y kickoff naive rechazados en pregame.
- 1X2 sin draw o outcomes de books/snapshots distintos => incomplete/invalid.
- NBA spread home/away con líneas distintas no se combina.
- totals over/under con líneas o periodos distintos no se combina.
- líneas alternativas se conservan separadas.
- consensus y best executable price son objetos distintos.
- fixture ID conflictivo, home/away invertido y equipos ambiguos fallan cerrado.

### Proveedor secundario y créditos
- fixture sin markets puede servir consulta de calendario, nunca de odds.
- esquema de odds no verificado => unsupported/incomplete, no inventar precios.
- parsing parcial no se convierte silenciosamente en éxito vacío.
- contabilización de créditos probada con mock para distinguir intento/reserva/consumo.
- ningún test usa red, claves reales ni créditos; HttpClient y reloj inyectables.

## 8. Orden de implementación
P0: envelope tipado + validadores puros; fallback ante unsupported/incomplete/invalid; cache DTO estable/versionado; tests offline de fallback, caché, outcomes, líneas y tiempo.
P1: JSON canónico/version namespace; separar capacidades calendario/odds; aclarar ledger de créditos; preservar observaciones por book/outcome/line.

## 9. Criterios de aceptación
- todos los estados cubiertos por unit tests;
- fallback no se detiene ante proveedor incapaz de servir mercado;
- cache miss/hit igualdad estructural y de tipos;
- no mezclar outcomes/líneas entre books/snapshots;
- tests sin red y CI asociado al SHA exacto;
- sin regresión de consumers legacy;
- sin activación de modelo, stake ni ruta de producción.

## 10. Estado
Diseño y plan inicial completados. En el tramo posterior se implementó una primera parte del P0 en `backend/app/providers/registry.py` y se añadieron pruebas offline en `backend/tests/test_v2.py` (commits `d36d37ed1ca445b380546bea7c2ceb82df172bb5`, `430024e28a865b48e70d8f07ba30afe57b23a75f` y `a038b0d66d594421b87bf268acd041b222ccc865`). El registry ahora rechaza respuestas odds vacías, no reconocidas o sin mercados y continúa el fallback; reconstruye `NormalizedMatch` desde caché y valida entradas cacheadas antes de devolverlas.

Esta implementación es parcial: aún no valida odds/outcomes/líneas/timestamps/book identity, no implementa los seis estados completos, ni versiona/canonicaliza la cache key. No se modificaron schema, migraciones, datos ni adaptadores de proveedores. Las pruebas añadidas no se han ejecutado localmente; GitHub Actions no muestra runs ni status checks para el HEAD documentado. No se afirma CI verde ni tests pasados. La continuidad y el detalle exacto están en la sección 15 de `docs/wolfedge-master-work-map-2026-12-31.md`. No se hicieron llamadas a APIs deportivas ni se consumieron créditos.


## 11. Implementación P0 adicional — validación semántica de cuotas (31-12-2026)

Se amplió `backend/app/providers/registry.py`:
- Precios home/away/draw deben ser numéricos finitos, no booleanos y estrictamente mayores que 1.0.
- Spread/totals requieren línea numérica finita.
- Los mercados soportados por el validador son `spread`, `totals` y `h2h`; otro nombre se clasifica como `unsupported`.
- `n_books` debe ser entero positivo.
- El timestamp de mercado debe ser aware, no futuro y no superar el TTL de cuotas configurado.
- Los campos temporales de evento requieren timezone.
- `h2h` en ligas de Soccer conocidas requiere `price_draw`; NBA no hereda esa condición.
- Se propagan parámetros y TTL al validar también la caché de fallback.

Se añadieron tests offline para precios 1.0/cero/negativos/NaN/infinito/boolean/string, timestamp futuro, cuota más antigua que TTL y Soccer h2h sin empate. El fixture de mercado ahora incluye `n_books` y `fetched_at`.

**Límites:** esto no valida todavía la identidad de bookmaker por outcome, consistencia de línea entre snapshots, mercado/periodo/selection ID, ni reglas de liquidación. La estructura actual de `NormalizedMatch` agrega precios y no conserva bookmaker-level rows; no se debe afirmar que esta validación resuelve esos problemas.

**Ejecución:** se intentó obtener el repositorio para ejecutar `python -m unittest tests.test_v2`, pero el entorno de ejecución no pudo resolver `github.com`. Por tanto, las pruebas no se ejecutaron. GitHub Actions/status checks se consultarán para el SHA final; cero ejecuciones no equivalen a CI verde.


## 12. Preservación de observaciones individuales (31-12-2026)

Auditoría de `OddsApi._normalize` confirma pérdida de identidad bookmaker/outcome: spread y totals promedian precios de filas agregadas por línea mediana; H2H toma máximos independientes de Home/Away/Draw que pueden proceder de casas distintas. El DTO `NormalizedMatch` y `OddsSnap` solo exponen el resultado agregado. El timestamp de mercado agregado no conserva el timestamp individual de cada selección.

Se documentó diseño aditivo en `docs/odds-observation-preservation-design-2026-12-31.md` (commit `2873b2b61d9a15d68092b051d3425178a9b8a4bc`). Propone `NormalizedMatch.observations` opcional, con una fila por provider/event/bookmaker/market/period/outcome/line/price/observed_at/received_at/hash/normalizer_version, manteniendo intactos los campos legacy. Define agrupación coherente para 1X2, spread y totals, y separa `ConsensusMarketView` de `ExecutableQuote`.

**Decisión:** no tocar runtime, OddsSnap, ORM ni migraciones hasta completar inventario de serializadores/consumidores y pruebas offline de no mezcla, compatibilidad de caché y DTO histórico. La persistencia futura deberá ser append-only e idempotente y enlazar cada predicción a la observación exacta.

**Verificación:** auditoría estática en baseline `61d681acf3af8335e237e7662e02372d5cf9edfd`. PR #6 sigue abierto/draft/no fusionado/mergeable=false. Para ese SHA no hay workflow runs push/pull_request ni status checks. Tests no ejecutados. No se llamó a proveedores ni se consumieron créditos; no hubo cambios de schema, datos, modelos, stakes, main, merge, deploy o Cloudflare.


## 13. DTO aditivo implementado

Se añadió `OddsObservation` y `NormalizedMatch.observations` opcional. TheOddsApi preserva outcome-level observations con bookmaker key/title, market, outcome, line, odds decimal, observed_at, received_at, raw hash y normalizer version. El periodo se etiqueta `provider_default` porque no se demuestra explícitamente en el payload actual. Registry/cache reconstruye observaciones tipadas y valida precio/timestamps. Los mercados agregados legacy se mantienen intactos para compatibilidad.

Tests offline nuevos cubren separación de books/outcomes, líneas de spread/totals, hash/timestamps, construcción tipada y cache round-trip. Pendiente ejecutar CI del SHA final.

La extensión no cambia la autoridad de Top5/Prediction: OddsSnap y selección siguen usando agregados legacy. No se ha construido aún un mercado ejecutable por bookmaker, ni persistencia append-only o enlace exacto a predicción. No considerar resuelto el riesgo de mezclar casas en consumidores legacy.

La cobertura añadida comprende 7 tests offline escritos, incluidos cache round-trip, compatibilidad de DTO legacy y rechazo de timestamps futuros. No se declaran aprobados hasta CI del SHA exacto.
