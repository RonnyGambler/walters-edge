# WolfEdge — auditoría de alineación del producto

**Fecha:** 30 de diciembre de 2026  
**Rama revisada:** `staging/p0-security`  
**Alcance:** lectura estática de `docs/index.html`, `docs/top5.js`, `README.md` y contratos de motores/datos. No se modificó la interfaz ni se ejecutó el sitio contra datos live.

## 1. Dictamen

La interfaz tiene una identidad visual reconocible —tema oscuro, acento verde, tipografía display y tarjetas—, pero hoy comunica un nivel de madurez predictiva superior al que la evidencia permite afirmar. La prioridad no es añadir más adornos: es alinear promesa, datos, cálculos y estado de validación, y después pulir la experiencia visual.

El backend de staging ya contiene motores experimentales separados y una ruta SOC shadow, pero eso no equivale a un motor validado para el usuario. La página principal sigue incluyendo una capa matemática propia en JavaScript, con supuestos y textos que deben reconciliarse con el estado real de los motores.

## 2. Hallazgos comprobados

### P0 — Confianza y representación del estado

1. El hero usa «CAZA LAS GRANDES GANANCIAS» y una tarjeta de características dice «Modelo IA». No se ha demostrado edge OOS ni rentabilidad, y los motores SOC/NBA especializados siguen en shadow/offline. El lenguaje actual puede inducir a interpretar como validado algo que no lo está.
2. `docs/top5.js` sí incluye un aviso de «Modo prueba (modelo sin calibrar)» y explica que la calidad de datos no es probabilidad de acierto. Esa cautela queda visualmente subordinada frente al mensaje comercial del hero y a las unidades monetarias.
3. El cálculo de spread usa `FLAT_ODDS = 1.91` cuando no hay cuota real del hándicap; moneyline aplica una conversión estimada a partir de probabilidades del feed y un margen supuesto. Las tarjetas muestran explícitamente «Cuota (est.)», pero siguen calculando EV y unidades sobre esas estimaciones. No debe presentarse como valor de mercado verificado ni como señal accionable.
4. El stake visible se deriva de un bankroll editable en navegador y de parámetros heurísticos del frontend. El estado de calibración del backend no convierte por sí solo esa ruta de interfaz en una recomendación validada.

### P1 — Integridad de datos y claridad operativa

1. `docs/index.html` contiene un calendario fallback `SCHED` con fixtures fechados entre el 2 y el 10 de diciembre de 2026. Si se utiliza el fallback fuera de ese periodo, la página debe etiquetarlo inequívocamente como snapshot histórico y no mezclarlo con «hoy».
2. La página explica que parte de las tendencias procede de ESPN y que xG, córners y tarjetas aparecen como no disponibles en ese feed. La estrategia actual de WolfEdge prioriza datos SOC xG verificados en backend; hay que definir una única jerarquía de fuentes y etiquetar cada dato con fuente, hora y cobertura.
3. La «calidad de datos» es un score de completitud/liquidez/consistencia/frescura/sanity, no una probabilidad calibrada. Debe mantenerse esa distinción en cada superficie, especialmente en móvil.
4. El historial de versiones del Top 5 se almacena en `localStorage` por navegador. Es útil como historial personal local, pero no es un ledger central ni una prueba de rendimiento OOS.

### P2 — Arquitectura de interfaz y mantenimiento

1. `docs/index.html` concentra estructura, una hoja CSS extensa con varias capas de redefiniciones y lógica de aplicación inline. Hay reglas repetidas para tokens, header, hero y responsive; eso eleva el riesgo de regresiones visuales y dificulta una evolución coherente.
2. `docs/top5.js` mezcla matemática, selección, textos metodológicos, renderizado, historial local y parche de `analyze()`. Debe separarse por responsabilidades antes de crecer el producto.
3. La navegación principal muestra NFL, NBA, MLB, fútbol y NHL, aunque la prioridad de producto definida es SOC + NBA. Los deportes secundarios no deben desaparecer sin decisión, pero tampoco competir por el foco del primer release premium.
4. La interfaz usa varios conceptos (Top 5, Combinada, explorador, ratings manuales, herramientas y registro) en una sola página. La jerarquía actual prioriza densidad de funciones frente a un recorrido guiado.

## 3. Dirección recomendada

### Fase A — Transparencia antes de rediseñar

- Cambiar el copy de promesa de ganancias por una propuesta de análisis, evidencia y disciplina de riesgo.
- Mostrar un estado visible y consistente: experimental/shadow, validación insuficiente, datos incompletos o validado. No usar «IA» como etiqueta genérica.
- No mostrar EV/unidades como recomendación cuando la cuota sea estimada o el modelo no esté calibrado; separar «simulación» de «mercado verificado».
- Identificar fuente y timestamp de calendario, cuotas, resultados, xG y lesiones. Si falta frescura/cobertura, abstenerse.

### Fase B — Producto principal SOC

- Priorizar una ficha de partido de fútbol con probabilidades 1X2, goles esperados, distribución de marcadores, forma/xG as-of, disponibilidad de alineaciones/lesiones y comparación con mercado cuando haya cuotas reales.
- Mostrar el razonamiento y los límites de cobertura sin abrumar.
- Mantener el motor en shadow hasta completar walk-forward y holdout OOS suficiente; reportar Brier, Log Loss, calibración y tamaño de muestra, sin claims de rentabilidad no demostrados.

### Fase C — NBA como experiencia y motor independiente

- Construir una ficha NBA propia alrededor de eficiencia, pace, ratings de ataque/defensa y disponibilidad/rotación solo cuando los datos tengan proveedor y crosswalk verificables.
- No reutilizar parámetros de fútbol ni inventar winner probabilities desde el evaluador actual de MAE/RMSE.
- Mantener NBA sin activación hasta resolver fuente, mapeo de partidos y validación temporal.

### Fase D — Sistema visual premium

- Consolidar tokens, tipografía, espaciado, estados, tarjetas y responsive en un sistema único.
- Separar shell/navegación, vistas de deporte, partido, explorador e historial.
- Diseñar primero móvil, con jerarquía clara: contexto del partido → calidad/cobertura → análisis → mercado → evaluación histórica.
- Mantener accesibilidad, reduced-motion, contraste y estados vacíos/errores.

## 4. Gates de aceptación

No se considerará terminado un rediseño o motor por su apariencia. Cada release debe pasar:

- **Veracidad:** cada número tiene fuente, timestamp, definición y cobertura.
- **Temporalidad:** ningún dato posterior al cutoff entra en el análisis prepartido.
- **Modelo:** métricas walk-forward/OOS reproducibles, separadas por deporte y versión; no inventar muestras.
- **Mercado:** cuotas reales y frescas diferenciadas de estimaciones o líneas de referencia.
- **Abstención:** datos insuficientes, stale o no verificados producen «sin análisis»/«sin señal», no relleno.
- **UX:** móvil, accesibilidad, rendimiento, estados de carga/error/vacío y consistencia visual probados.
- **Seguridad:** la UI no puede elevar stakes ni activar motores shadow.

## 5. Secuencia y estado de trabajo (30 de diciembre de 2026)

### P0 — Seguridad, persistencia y contexto de jugadores

- El writer append-only de lesiones, sus modelos, constraints y migration 0020 están implementados en staging; la adquisición real y el wiring live permanecen desconectados.
- Los resolvers bitemporales de identidad de jugador/equipo y afiliación, sus correcciones/revocaciones append-only y el pipeline offline de observaciones/fusión/minutos están implementados y cubiertos por tests.
- El diseño de persistencia y revisión de crosswalks está documentado en `docs/player-identity-persistence-design.md`; no hay tablas/migración de crosswalks ni mappings reales.
- Cerrar las pruebas de regresión del scope de correcciones y confirmar CI sobre el último HEAD.
- Tras cerrar esos gates, congelar hardening salvo defectos o riesgos de seguridad demostrables.

### P1 — Contrato de análisis y verticales SOC/NBA

1. Definir y validar el contrato de datos que alimentará las vistas SOC/NBA y reconciliar la matemática frontend con los motores backend; no mantener dos motores contradictorios.
2. Construir primero la ficha SOC y sus estados de evidencia, procedencia, temporalidad y abstención.
3. Completar evaluación walk-forward/OOS SOC con muestras y métricas reales.
4. Construir la experiencia y motor NBA independientes cuando la fuente y el crosswalk de partidos estén validados.

### Producto y promoción

Rediseñar la experiencia visual después de fijar el contrato de datos, priorizando móvil y accesibilidad. Solo con datos y evaluación demostrados se decidirá qué módulos pasan de shadow a una presentación de producción. Activación de modelos y stakes requiere autorización separada.

**Restricciones:** todo cambio de código se mantiene en `staging/p0-security`. No se modifica `main`, no se fusiona ni despliega, no se activan modelos, no se ejecutan backfills ni llamadas pagadas a proveedores sin aprobación explícita.


### Follow-up P0 — lifecycle canónico y scope de competición (30 de diciembre de 2026)

Se amplió el diseño de identidad de jugadores sin introducir todavía comportamiento runtime:

- Player queda definido como participante deportivo canónico, con ID interno estable y separado por deporte; su alta, activación, crosswalk y fusión requieren decisiones auditables independientes.
- Competition y su edición/temporada se modelan conceptualmente por separado de la cadena heredada Match.league.
- La afiliación futura se resolverá dentro del contexto del fixture, con clase de relación, competición, equipo esperado y cutoff de conocimiento.
- Se separan identidad, afiliación, cobertura de fuente y elegibilidad. Una relación contractual no prueba roster, convocatoria, titularidad, minutos ni disponibilidad.
- Se añadieron escenarios de aceptación SOC/NBA y reglas fail-closed para relaciones simultáneas legítimas, cesiones, equipos reserva/desarrollo, temporadas y hechos conocidos después del cutoff.

**Estado:** diseño documentado en docs/player-identity-persistence-design.md y referenciado desde docs/team-player-identity-contract.md. Pendientes la revisión de dominio, taxonomía final, catálogo, permisos, licencias/retención y CI atribuible al código actual. No se crearon tablas, migraciones, mappings reales ni wiring operativo.


### Follow-up P0 — taxonomía de relaciones y gobierno de identidad (30 de diciembre de 2026)

Se amplió el diseño conceptual para evitar que un único vínculo Player-Team represente hechos incompatibles:
- relación contractual, roster de club/selección/academia/reserva/desarrollo, cesión, inscripción por edición de competición, selección para fixture y lineup quedan como familias probatorias separadas;
- club de origen y receptor de una cesión no se convierten automáticamente en equipos elegibles;
- la elegibilidad para un fixture exige evidencia contextual y no se infiere de contrato, roster o inscripción;
- conflictos se limitan al mismo contexto, tipo de hecho y cutoff; scopes legítimos simultáneos no colisionan globalmente;
- se proponen roles de contribución, revisión, aprobación, administración de identidad y auditoría, con doble aprobación para operaciones de alto impacto.

**Estado:** propuesta documental pendiente de aprobación del propietario del dominio y validación de licencias/retención. No hay enums definitivos, roles configurados, cambios runtime, tablas, migraciones, mappings reales ni adquisición de datos.


### Follow-up P0 — catálogo de competición y edición (30 de diciembre de 2026)

El diseño distingue competición estable, edición/temporada y fase opcional. Los crosswalks de Competition y CompetitionEdition tienen namespaces separados y conservan vigencia, tiempo de conocimiento y evidencia. No se infiere temporada por el año del kickoff ni se convierte `Match.league` en identidad canónica. Cuando solo hay evidencia de competición, la edición permanece sin resolver; las features que la necesitan deben abstenerse de usarla.

Se documentaron escenarios SOC/NBA, IDs externos cambiantes/reciclados, reglas de integridad y una migración futura aditiva sin backfill textual automático.

**Estado:** propuesta documental pendiente de aprobación de jerarquía, claves de edición, fases, cardinalidad y fuentes/licencias. No hay runtime, esquema, migraciones, IDs ni mappings nuevos.


### Follow-up P0 — revisión del ORM y namespace de fixtures (30 de diciembre de 2026)

La revisión estática de los modelos existentes confirma que Competition/CompetitionEdition no tienen catálogo ORM canónico. `Match.league`, `FixtureStatsSync.league/season`, `HistoricalSyncState.competition/season` y `ModelPrediction.league/competition` son campos de texto con propósitos operacionales o de snapshot. `Match` conserva unicidad por `(league, ext_id)`, sin sport/provider; `Team.api_id` está comentado como ID de API-Football y no es crosswalk multi-provider histórico.

Se registró como gate definir el namespace canónico de fixture y perfilar posibles colisiones antes de tocar constraints. La futura migración deberá ser aditiva, preservar etiquetas históricas y no hacer backfill automático.

**Estado:** revisión estática de código únicamente. Sin SQL, inspección de producción, migración, cambio ORM, backfill o consumo de proveedores.
### Follow-up P0 — identidad canónica de fixtures y temporalidad (30 de diciembre de 2026)

Se documentó `docs/fixture-identity-contract.md` tras revisar estáticamente el modelo Match, la ingesta genérica de cuotas, el worker histórico SOC y el contrato offline NBA. El diseño separa evento canónico, ID externo namespaced, crosswalk bitemporal y snapshots de atributos. Establece reglas para reprogramaciones, IDs reciclados, cambios de estado, correcciones de resultado, duplicados, alias y fusiones; añade escenarios SOC/NBA y reconstrucción estricta as-of.

Hallazgos relevantes: la constraint actual `(league, ext_id)` no incluye proveedor ni deporte; el upsert genérico puede unir por equipos/kickoff ±14 horas sin un crosswalk auditable; y el upsert SOC actualiza atributos de calendario en la fila operacional. Por ello, no se debe ampliar a multi-provider ni cambiar unicidad sin perfilar colisiones y definir compatibilidad.

**Estado:** contrato documental, sin cambios de ORM/runtime/migraciones, sin SQL ni inspección de datos, sin llamadas a proveedores ni backfills. Pendiente aprobación de dominio, namespaces oficiales por proveedor y plan de persistencia aditiva.
### Follow-up P0 — auditoría de compatibilidad de identidad de fixtures (30 de diciembre de 2026)

Se completó el mapa estático de dependencias desde Match hasta cuotas, estadísticas, predicciones, NBA history y settlement. La PK local Match.id se comparte con OddsSnap, Prediction, ModelPrediction y ShadowPrediction y debe permanecer estable. TeamStat y FixtureStatsSync todavía dependen de IDs numéricos con namespaces incompletos; NBA observations conservan IDs externos por proveedor pero no se conectan a Match mediante crosswalk; OddsSnap es un snapshot mutable y el settlement SOC toma el resultado actual de Match.

La auditoría recomienda persistencia aditiva y resolución namespaced antes de upsert, sin fuzzy matching. Los merges no reescriben match_id históricos. El historial de cuotas y la corrección de settlement necesitan contratos explícitos antes de usarse para backtests/reevaluación.

**Estado:** documentado en `docs/fixture-identity-compatibility-audit.md`. Revisión estática únicamente; sin SQL/DB inspection, cambios runtime/schema, migraciones, backfills ni proveedores.
### Follow-up P0 — revisión de precisión del preflight de fixtures (30 de diciembre de 2026)

Se revisó estáticamente `docs/fixture-migration-preflight-plan.md` frente a los modelos y flujos. El join de TeamStat por fixture_id numérico aislado podía cruzar namespaces; FixtureStatsSync requería comparación NULL-safe; el preflight NBA debía comprobar reciprocidad; y OddsSnap no representa un histórico completo de mercado. También se documentó que el settlement shadow congela outcome/marcador, pero aún no conserva una referencia/versionado suficiente de la evidencia de resultado para una corrección auditable completa.

El detalle y las consultas candidatas revisadas están en `docs/fixture-preflight-query-review.md`. Se requiere probarlas sobre schema sintético antes de cualquier acceso read-only real. Sin SQL ejecutado, cambios runtime, migraciones o backfills.
### Follow-up P0 — evidencia de resultados y correcciones de settlement (30 de diciembre de 2026)

La revisión del settlement shadow encontró que el worker copia outcome y marcador del Match actual a `ShadowPrediction.result` y evita sobrescribir un resultado ya registrado, pero no enlaza el settlement a una observación de resultado con provider namespace, referencia, hash y versión. `HistoricalCorrection` conserva algunos cambios de resultado, pero no constituye un ledger general de settlement/revision ni está conectado al flujo shadow.

Se definió en `docs/shadow-settlement-evidence-contract.md` una separación entre Match projection, ResultObservation, SettlementEvent y SettlementRevision, con reconstrucción original-as-known y latest-approved separadas. Se incluyeron reglas SOC/NBA y gates de fuente, licencias, revisión y concurrencia.

**Estado:** diseño documental. Sin cambios runtime/ORM/schema, sin SQL, sin proveedores ni backfills.

### Aclaración de alcance multideporte — prioridad de desarrollo, no exclusión

WolfEdge conserva el alcance de aproximadamente cinco deportes previsto para el producto. La prioridad actual de implementación y aprendizaje se concentra temporalmente en Soccer (SOC) y Basketball (NBA), para estabilizar contratos, datos y evaluación cuantitativa antes de reintegrar progresivamente los demás deportes. Esta priorización no elimina ni descarta los otros deportes del roadmap. Los contratos compartidos deben permitir extensiones por deporte sin asumir que las taxonomías, mercados, calendarios, reglas de resultado o fuentes de un deporte se aplican a los demás.
