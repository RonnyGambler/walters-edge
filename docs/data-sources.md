# WolfEdge — fuentes de datos y estrategia sin presupuesto

**Revisión:** 30 de diciembre de 2026. Los límites de los planes gratuitos cambian; comprobar siempre los términos antes de desplegar o monetizar.

## Principio de diseño

No completar campos ausentes con estimaciones disfrazadas de datos reales. Cada dato debe conservar proveedor, hora de actualización, cobertura y estado de validación. Si falta una alineación, lesión, cuota o estadística crítica, el sistema debe mostrarlo y abstenerse de publicar una selección que dependa de ella.

## Fuentes recomendadas

| Deporte / dato | Fuente sin coste inicial | Qué aporta | Límites y uso recomendado |
|---|---|---|---|
| NFL — resultados, jugadas, estadísticas, rosters, depth charts e informes de lesiones | [nflverse](https://nflverse.com/data.html) | Amplio histórico y datos de temporada actual; varias tablas se actualizan a diario | Excelente base gratuita. La mayoría de los datasets son CC BY 4.0; algunos datos de FTN y conjuntos concretos tienen licencias distintas. Atribuir y revisar la licencia del archivo exacto. Un depth chart no confirma la alineación titular final. |
| Fútbol — fixtures, estadísticas, xG cuando está cubierto, lesiones, lineups y player stats | [API-Football](https://www.api-football.com/pricing) | Plan Free anunciado con 100 peticiones/día y endpoints de fixtures, lineups, injuries y player statistics | Cobertura declarada por liga/temporada y no garantizada por partido. La guía oficial de oct 2026 indica histórico Free Year-4 a Year-2 y solo 3 páginas de /players (20 por página). WolfEdge reserva 85 peticiones/día; no integra aún lineups ni player stats. Confirmar límites de cuenta antes de importar. |
| MLB — calendario, boxscore, rosters y datos de partido | [MLB Stats API](https://statsapi.mlb.com) | Endpoints públicos usados por la comunidad | No se ha verificado un SLA ni un contrato público de API para uso comercial. Tratar como fuente experimental, con caché y atribución; no depender de ella como único proveedor. |
| NBA — calendario básico | [BALLDONTLIE](https://docs.balldontlie.io/) | El plan gratuito incluye equipos, jugadores y partidos | La documentación actual muestra 5 peticiones/minuto en el nivel gratuito; estadísticas de jugador por partido, lesiones y datos avanzados requieren planes de pago. Útil como calendario, no como fuente gratuita completa de análisis. |
| NHL — calendario y clasificación | [NHL Web API](https://api-web.nhle.com/v1) | Endpoints públicos de calendario y standings | El adaptador actual usa calendario/clasificación. No aporta actualmente un portero titular verificado ni Corsi/Fenwick/PDO. No tratar un roster como confirmación de goalie. |
| Cuotas — spreads y precios | [The Odds API](https://the-odds-api.com/) | Plan gratuito anunciado con 500 créditos/mes | WolfEdge prioriza NBA, Premier League, LaLiga, Serie A, Bundesliga y Champions League. Solicita solo spreads y una región por deporte (1 crédito por competición y ciclo); limita el refresco compartido a 12 h. NBA scores consume 2 créditos/día. |
| Clima | [Open-Meteo](https://open-meteo.com/en/terms) | Pronóstico sin clave y sin registro | El uso gratuito está limitado a fines no comerciales (hasta 10.000 llamadas/día) y requiere atribución CC BY 4.0. Si WolfEdge se monetiza, obtener un plan/licencia comercial o retirar esa dependencia. |
| Noticias | [NewsAPI](https://newsapi.org/pricing) | Búsqueda y titulares | El plan Developer gratuito es solo para desarrollo/pruebas, los artículos llegan con 24 h de retraso y no se permite staging/producción. No usarlo como dependencia de la página publicada. |

## Qué está realmente conectado en el código actual

- **Cuotas:** The Odds API es el proveedor principal. Odds-API.io está conectado solo como fuente de eventos/calendario: su adaptador no implementa la normalización de cuotas y devuelve mercados vacíos. No debe contarse como respaldo real de precios.
- **Fútbol:** API-Football está conectado para fixtures, últimos partidos, estadísticas de fixture e injuries. El plan gratuito publica 100 peticiones/día; el backend limita el uso interno a 85/día para dejar margen. Lineups y player stats por fixture/temporada están documentados pero no implementados. La guía oficial de octubre de 2026 indica que el plan Free solo da acceso a las tres primeras páginas de /players (20 por página) y a temporadas Year-4 a Year-2; validar estos límites en el dashboard antes de cualquier importación.
- **NFL/NBA/MLB — lesiones:** RotoWire requiere clave de pago; el adaptador de SportsDataIO es un enganche sin implementación de endpoints. El archivo local `backend/app/data/injuries.json` está vacío. Por eso no hay hoy un feed automático y gratuito de lesiones para esos tres deportes. El código ya trata el archivo vacío como “desconocido”, no como “todos sanos”. El mapa `backend/app/data/player_values.json` también está vacío para NFL, NBA, MLB y SOC: las ausencias no tienen hoy una ponderación individual validada y no deben recibir un impacto inventado. En fútbol, API-Football aporta jugadores potencialmente ausentes, pero si el texto de estado no permite clasificarlo se guarda como `unknown`, no como baja confirmada; el peso de cada jugador sigue sin estar calibrado.
- **NFL — estadísticas:** nflverse todavía no está integrado como proveedor de producción; es la opción prioritaria para añadirlo sin pagar.
- **NBA/MLB:** los adaptadores de estadísticas de SportsDataIO están pendientes. API-Sports se usa en el bootstrap histórico con IDs/esquemas que el propio código marca como pendientes de verificación; no constituye un feed continuo de estadísticas actuales.
- **NHL:** calendario/clasificación pública, sin alineaciones ni goalie confirmado.
- **Noticias:** NewsAPI requiere clave y el scraping está apagado por defecto.
- **Alineaciones:** no hay una tabla/modelo de alineaciones ni una ruta de ingesta de titulares confirmados en la aplicación actual. No mostrar “alineación confirmada” hasta implementar una fuente, guardar su hora y validar el estado del evento. El motor ahora exige un registro `lineups:match:{id}` confirmado y reciente (máximo 12 h) para QB/goalie en NFL/NHL; como todavía no hay proveedor que lo escriba, esas selecciones quedan bloqueadas en vez de asumir disponibilidad.

## Controles recientes de calidad del modelo

- Los ratings del motor activo deben pertenecer al mismo deporte, haberse recalculado antes del kickoff y tener como máximo 7 días de antigüedad.
- Además, cada equipo necesita al menos 5 partidos completos previos dentro de los últimos 420 días; los registros con marcador incompleto no entran en el recálculo.
- El motor mantiene bloqueada la apuesta si falta rating o si los datos críticos no son suficientes.
- La versión del motor subió a `walters-core-v2`; una calibración vinculada a una versión anterior no debe reactivarse.
- **Calibración separada por deporte implementada en staging:** los parámetros se almacenan en `calibration_nba.json` y `calibration_soc.json`; el runtime selecciona el archivo según el deporte y valida versión, procedencia y muestra. Esto separa los parámetros, pero no convierte todavía los motores predictivos en sistemas live independientes: la ruta operativa sigue usando `walters-core-v2` compartido.
- **Validación aún pendiente:** no hay suficientes predicciones reales, versionadas y OOS para demostrar calibración útil en NBA o SOC. Los motores `nba-efficiency-pace-v1` y `soccer-poisson-xg-v1` continúan en shadow/offline; no se han conectado a stakes. `calibration_required` permanece activado y los stakes siguen bloqueados hasta completar la evidencia y una activación manual por deporte.

## Restricción real de The Odds API

La configuración de staging se ha rediseñado para el plan gratuito, sin aumentar el presupuesto:

- **Ligas prioritarias:** NBA, Premier League, LaLiga, Serie A, Bundesliga y Champions League.
- **Mercado:** solo spreads, una región por deporte (US para NBA y EU para fútbol): 1 crédito por liga y ciclo.
- **Caché compartida:** la ingesta tradicional y el motor activo consumen el mismo snapshot del registro de proveedores; el registro devuelve primero la caché vigente, sin llamar otra vez al proveedor. Ambos jobs programados usan la misma ventana de 72 horas y caché de 12 horas. Se elimina la segunda consulta directa del motor activo.
- **Frecuencia presupuestada:** hasta dos ciclos completos al día = 12 créditos/día. Los resultados de NBA usan 2 créditos/día; los resultados de fútbol proceden de API-Football. Consumo teórico máximo: 14 créditos/día o 420 créditos en 30 días, dentro del tope interno de 16/día y 450/mes (reserva mensual de 30 créditos).
- **Frescura:** el motor activo rechaza cuotas cuyo timestamp de mercado tenga más de 60 minutos. Por tanto, con el plan gratuito habrá ventanas sin selecciones cuando el snapshot ya no sea fresco; se prefiere abstenerse antes que presentar una cuota antigua como actual.
- **Cobertura de mercados:** h2h y totals dejan de descargarse en esta ruta de bajo coste. La generación activa prioriza spread; no se debe inferir disponibilidad de otros mercados.

El proveedor consulta primero el endpoint gratuito `/sports` para saltar competiciones fuera de temporada. El presupuesto diario y mensual se reserva en una única operación atómica compartida por los procesos antes de cada solicitud; si Redis/PostgreSQL no puede garantizar la reserva, la llamada se bloquea. Una solicitud fallida conserva su reserva para evitar reintentos sin contabilizar. Los mercados solo se agregan cuando cada bookmaker aporta ambos lados con precios decimales válidos y un `last_update` de mercado parseable y timezone-aware; el timestamp del snapshot es el más antiguo entre las cuotas realmente agregadas. Los resultados de fútbol se mantienen separados mediante API-Football; el contador de esa fuente conserva su propio límite de 85 peticiones/día.

**Conclusión:** el plan gratuito permite dar prioridad a las seis competiciones seleccionadas, pero no cuotas continuamente actualizadas ni todos los mercados. La disponibilidad de picks queda condicionada a que el snapshot tenga menos de 60 minutos. Si se necesita cobertura casi continua, habrá que aumentar presupuesto o añadir una fuente licenciada; nunca se debe simular frescura con caché antigua.

## Orden recomendado de integración

1. **Fútbol (SOC):** prioridad inicial Premier League y después LaLiga, Serie A, Bundesliga y Champions League. Mantener API-Football dentro del presupuesto de 85 peticiones/día; completar la cobertura verificable de xG/estadísticas y, cuando sea viable, lineups con estado confirmado/provisional.
2. **NBA:** seleccionar primero un proveedor con licencia, cobertura histórica y estadísticas avanzadas prepartido suficientes. BALLDONTLIE gratuito sirve para calendario básico, no para alimentar por sí solo el motor de eficiencia. No ejecutar backfills ni consumir créditos hasta aprobar proveedor, presupuesto y alcance.
3. **Cuotas:** mantener el presupuesto de créditos y la rotación de ligas; una sola región y un mercado por petición es el punto de partida más económico, si el mercado existe para esa liga.
4. **Lesiones y alineaciones:** si no existe una fuente gratuita y verificable, mostrar “no disponible” y bloquear los picks que requieran ese dato. No comprar RotoWire/SportsDataIO mientras el presupuesto sea cero.
5. **NFL/MLB/NHL:** quedan en segundo plano. Integrar nflverse u otros adaptadores solo después de completar las prioridades SOC/NBA y verificar cobertura, estabilidad, licencia y frescura.

## Referencias

- [The Odds API — guía de cuotas y coste de créditos](https://the-odds-api.com/liveapi/guides/v4/)
- [API-Football — planes](https://www.api-football.com/pricing)
- [nflverse — datasets y licencias](https://nflverse.com/data.html)
- [BALLDONTLIE — planes y límites](https://www.balldontlie.io/account/)
- [Open-Meteo — términos](https://open-meteo.com/en/terms)
- [NewsAPI — planes y restricciones](https://newsapi.org/pricing)
