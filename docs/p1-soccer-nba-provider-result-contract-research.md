# WolfEdge — investigación de contratos públicos de resultados SOC/NBA

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** investigación documental externa; no se ha conectado ni llamado a ningún proveedor deportivo.

## 1. Objetivo

Contrastar los campos que publican las documentaciones de API-Sports/API-Football y API-Sports Basketball/NBA con el contrato interno de evidencia de resultados. Esta revisión sirve para preparar adaptadores y cobertura; no selecciona proveedor definitivo ni constituye autorización de adquisición.

## 2. Soccer — API-Football v3

La documentación oficial del endpoint `/fixtures` expone:
- fixture ID, fecha/timestamp, estado corto/largo y elapsed;
- equipos local/visitante y goles actuales;
- score separado para `halftime`, `fulltime`, `extratime` y `penalty`;
- periodo y venue, además de liga/season/round.

Fuente: [API-Football v3 — Fixtures](https://www.api-football.com/documentation-v3#tag/Fixtures/operation/get-fixtures).

La documentación describe códigos de estado diferenciados, entre ellos:
- `FT`: final en tiempo reglamentario;
- `AET`: final después de prórroga;
- `PEN`: decidido por penaltis;
- `PST`, `CANC`, `ABD`, `AWD`, `WO`: estados administrativos/no ordinarios que no deben colapsarse a un final normal.

El significado de estos estados refuerza que no debemos transformar todo «finished» en el mismo label. La semántica del mercado SOC 1X2 debe decidir explícitamente si usa tiempo reglamentario o incluye prórroga/penaltis y cómo trata abandoned/awarded/forfeit. El adaptador debe conservar score por periodo y código raw.

## 3. Basketball/NBA — API-Sports

La documentación oficial de API-Sports NBA v2 muestra:
- game ID, date/start/end/duration;
- status code y label;
- period current/total;
- equipos visitantes/locales con IDs;
- puntos finales y líneascores por cuarto.

Fuente: [API-Sports — NBA v2 Games](https://api-sports.io/documentation/nba/v2#tag/Games/operation/get-games).

La documentación oficial de API-Sports Basketball v1 mantiene score desglosado por `quarter_1`–`quarter_4`, `over_time` y `total`, además de estado y equipos.

Fuente: [API-Sports — Basketball v1](https://api-sports.io/documentation/basketball/v1#tag/Games).

La documentación de producto indica que el servicio de basketball publica cobertura por competición y planes con cuota diaria; el plan gratuito indica 100 requests/día. Las cuotas de fútbol y basketball se consultan por producto y no deben asumirse compartidas.

Fuente: [API-Sports — Basketball API coverage and plans](https://api-sports.io/sports/basketball).

**Implicación:** guardar puntos por cuarto, overtime y total como campos distintos. El score final y los box-score stats son objetos de evidencia separados. No asumir que un update del box score implica un cambio del ganador.

## 4. Comparación de contrato

| Necesidad WolfEdge | SOC API-Football | NBA/Basketball API-Sports | Regla interna |
|---|---|---|---|
| Identidad externa | Fixture ID | Game ID | Namespaced por provider/product/sport/entity kind |
| Estado | Código corto y descripción | Código corto y descripción | Conservar raw y normalizado; no colapsar estados |
| Resultado final | Goles y score por periodo | Puntos y linescore por periodo | Mantener semántica de mercado fuera del normalizador genérico |
| Prórroga | Campo extra time separado | Campo overtime/periodos separado | No mezclar con regulación en la observación raw |
| Localía | Home/away teams | Home/visitor teams | Venue/localía no sustituye crosswalk canónico |
| Tiempo | Fecha/timestamp de fixture | Fecha/start/end/timestamp | No usarlo como captured_at |
| Correcciones | La documentación revisada no especifica un historial inmutable de revisiones | La documentación revisada no especifica un historial inmutable de revisiones | Capturar cada respuesta, hash, captured_at y normalizer version en WolfEdge |

## 5. Gaps que las páginas consultadas no resuelven

Las páginas consultadas documentan shape de respuesta y cobertura, pero no acreditan por sí mismas:
- historial completo de correcciones y reversals;
- identificador de versión estable para cada cambio de score/status;
- timestamp garantizado de publicación original;
- garantías de que una respuesta histórica sea «as-known-at»;
- licencia concreta para retener, redistribuir o publicar los datos;
- retención permitida de payload raw y snapshots;
- estabilidad de IDs a través de temporadas, productos o proveedores.

No inferir estos atributos. WolfEdge debe capturar `captured_at` y `payload_hash` propios, conservar la respuesta raw bajo una política de retención aprobada y registrar la versión del normalizador. La identidad canónica requiere crosswalk explícito y revisado.

## 6. Proveedores y alternativas

- API-Football y API-Sports Basketball son candidatos documentados para SOC/NBA, pero aún no están aprobados como fuente de verdad.
- La integración de NBA Stats/`nba-com` aparece como una capacidad disponible de consulta de box scores en el entorno de herramientas, pero no se ha ejecutado. Se debe verificar su contrato, disponibilidad, términos y estabilidad antes de considerarla.
- No combinar IDs numéricos de distintos productos ni asumir que la misma marca implica el mismo namespace.
- No ejecutar una llamada para comprobar disponibilidad o cuota sin presupuesto, credenciales y autorización específica de adquisición.

## 7. Próximos pasos recomendados

1. Definir el namespace de cada producto/feed y el esquema de captura inmutable.
2. Revisar términos/licencia, retención, redistribución y uso de datos para el caso de producto WolfEdge.
3. Definir SOC 1X2 regulation/extra-time/penalties y los estados no ordinarios.
4. Definir NBA final/overtime y separar result vs box-score correction.
5. Diseñar tests de normalización offline con fixtures sintéticos derivados de las formas documentadas.
6. Solo después, fijar presupuesto y realizar una prueba controlada de disponibilidad/cuota; no descargar históricos completos.

## 8. Límites de esta investigación

Solo se consultaron páginas/documentación pública. No se ejecutaron endpoints deportivos, no se usaron claves, no se descargaron resultados reales, no se reservaron créditos de API-Football/API-Sports, no se creó proveedor en runtime y no se modificó schema, migration, DB, scheduler, live model, stake, deployment o `main`.

**Conclusión:** la forma documentada de las respuestas permite definir normalizadores offline para ambos deportes, pero no aporta la temporalidad ni el historial de correcciones que WolfEdge necesita para labels reproducibles. El contrato interno debe seguir siendo más estricto que el payload del proveedor.
