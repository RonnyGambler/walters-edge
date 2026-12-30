# WolfEdge — diseño de persistencia de identidad canónica y afiliaciones

**Fecha:** 30 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** diseño propuesto; no implementado, no migrado y no autorizado para datos reales.

## 1. Objetivo y alcance

Este documento define cómo persistir los crosswalks bitemporales usados por:

- `resolve_player_identity`;
- `resolve_team_identity`;
- `resolve_player_team_affiliation`.

La persistencia debe conservar el historial de lo que WolfEdge sabía, cuándo lo sabía y para qué periodo deportivo era válida cada asociación. No debe convertir una asociación actual de `teams.api_id` en una verdad histórica.

Este diseño no autoriza crear tablas, migraciones, cargar mappings reales, consultar proveedores, ejecutar backfills, consumir créditos ni conectar el resultado a los motores. Es una especificación para revisión antes de cualquier cambio de esquema.

## 2. Hallazgo del esquema actual

`Team.api_id` es un único ID externo nullable, con unicidad por deporte. No identifica explícitamente el proveedor y no conserva intervalos de validez, tiempo de conocimiento, correcciones ni procedencia. Por tanto:

- puede seguir utilizándose en los flujos heredados actuales;
- no debe ser la fuente de verdad para resolución histórica bitemporal;
- no se debe sobrescribir con una corrección y asumir que el pasado queda reconstruido;
- los nuevos resolvers deben consumir eventos de crosswalk cargados explícitamente desde la persistencia aprobada.

Los modelos de lesiones ya ofrecen un patrón útil de persistencia append-only y hashes, pero sus tablas son específicas de fetches/observaciones y no deben reutilizarse como almacén de identidad.

## 3. Modelo lógico propuesto

Se proponen tres familias de eventos, separadas por semántica:

### 3.1 Eventos de identidad de jugador

Campos conceptuales:

| Campo | Regla |
|---|---|
| event_id | UUID/string global, PK, inmutable |
| provider | Namespace exacto del proveedor |
| sport | Código cerrado del deporte |
| provider_player_id | ID externo como texto normalizado, nunca convertido a número por defecto |
| canonical_player_id | FK a jugador canónico; requerido en mapping, null en revoke |
| event_type | `mapping` o `revoke` |
| supersedes_event_id | Referencia opcional al evento anterior del mismo namespace |
| valid_from / valid_to | Intervalo semiabierto `[valid_from, valid_to)` |
| recorded_at | Timestamp UTC asignado por servidor al registrar el evento |
| source_ref | Referencia estable a la evidencia/registro de origen |
| evidence_hash | Hash del material de evidencia permitido |
| review_status | `proposed`, `approved` o `rejected` |
| reviewed_by / reviewed_at | Auditoría de la revisión |
| reason_code | Motivo normalizado de alta, corrección o revocación |

### 3.2 Eventos de identidad de equipo

Mismos campos y reglas, sustituyendo `provider_player_id` por `provider_team_id` y `canonical_player_id` por `canonical_team_id`.

### 3.3 Eventos de afiliación jugador-equipo

Campos conceptuales:

- `event_id`, `canonical_player_id`, `sport`, `canonical_team_id`;
- `event_type`, `supersedes_event_id`;
- `valid_from`, `valid_to`, `recorded_at`;
- `source_ref`, `evidence_hash`, estado y metadatos de revisión.

La afiliación no debe inferirse solo por una alineación, un nombre o una noticia. Cesiones, préstamos, equipos nacionales, equipos de reserva y cambios de competición pueden necesitar dimensiones adicionales. Antes de persistir casos de esos tipos se debe decidir si requieren `competition_id` u otro scope. No se deben comprimir en una afiliación ambigua.

## 4. Semántica temporal y de eventos

- Todos los timestamps se almacenan en UTC y se validan como timezone-aware en la frontera de aplicación.
- `valid_from` es inclusivo y `valid_to` exclusivo.
- `recorded_at` es tiempo de conocimiento y no se modifica.
- Un mapping solo se puede utilizar si `recorded_at < known_at` y el instante consultado cae dentro del intervalo de validez.
- Una corrección es un evento nuevo que referencia exactamente el evento anterior que sustituye; no actualiza ni elimina el anterior.
- Una revocación es un evento nuevo `event_type=revoke`, sin canonical ID, que debe referenciar el evento retirado.
- El objetivo de una corrección/revocación debe existir en el mismo namespace (proveedor, deporte e ID externo; o jugador canónico y deporte en afiliaciones) y tener un `recorded_at` anterior.
- Un evento futuro respecto de `known_at` no altera la reconstrucción de conocimiento anterior.
- Si quedan varias filas activas aplicables, el resolver devuelve `conflict`; nunca selecciona por orden, timestamp más reciente o coincidencia de nombre.
- Un mapping sin `event_id` puede admitirse solo como dato legado explícitamente marcado y no puede ser objetivo de una corrección. La futura persistencia debería exigir `event_id` en todos los eventos nuevos.
- No se debe permitir que una corrección o revocación retire eventos de otro proveedor, deporte, jugador o ID externo.

Los resolvers offline actuales implementan la regla de una sola fila activa y el cutoff bitemporal. Antes de usar persistencia real, el contrato deberá incorporar formalmente el estado de revisión y definir si las consultas solo cargan eventos aprobados. Los eventos propuestos/rechazados nunca pueden participar en la resolución productiva.

## 5. Integridad de base de datos

Restricciones propuestas:

1. PK global para `event_id`.
2. Check constraints para deporte, tipo de evento, estado de revisión y nulabilidad de canonical ID según `event_type`.
3. `valid_to IS NULL OR valid_to > valid_from`.
4. FK de canonical IDs a sus entidades.
5. Referencia de supersesión al evento objetivo; además de FK, validar igualdad de namespace y orden temporal mediante writer/trigger transaccional.
6. Índices de consulta por (provider, sport, provider ID, recorded_at) y por (canonical player/team, sport, valid_from, valid_to).
7. Índices/constraints para detectar IDs de evento duplicados y scopes inválidos.
8. Triggers append-only que rechacen UPDATE y DELETE de eventos aceptados. Las transiciones de revisión deben modelarse como nuevos eventos de auditoría, no como mutación del registro original.
9. Si se necesita retirar un evento aprobado, registrar un evento de revocación aprobado; no borrar el original.
10. La creación de eventos y sus referencias debe ocurrir en una transacción; no dejar una corrección huérfana ni una revocación parcial.

Un FK simple sobre `supersedes_event_id` no garantiza por sí solo que el evento objetivo pertenezca al mismo scope. Esa regla debe quedar protegida en el writer transaccional y, si la base de datos lo permite de forma mantenible, en una constraint/trigger. La aplicación debe fallar cerrada si no puede verificarla.

## 6. Revisión y aprobación

Flujo mínimo antes de que un mapping pueda alimentar análisis:

1. Ingesta o captura de una propuesta con fuente, referencia, timestamp y hash.
2. Validación sintáctica y de namespace.
3. Revisión humana de correspondencia entre IDs externos y entidad canónica.
4. Comprobación de intervalo de validez, posibles IDs reciclados y solapamientos.
5. Aprobación explícita y auditable.
6. Resolución de prueba con los cutoffs relevantes y comprobación de ausencia de conflictos.
7. Solo entonces, disponibilidad para consultas read-only de los motores.

El sistema no debe aprobar mappings automáticamente por similitud de nombres. El estado `proposed` no equivale a `verified`; `rejected` debe conservarse como evidencia de revisión, pero no alimentar el resolver.

## 7. Procedencia, privacidad y retención

- Persistir únicamente los campos necesarios para identidad y auditoría.
- No almacenar payloads completos de proveedor salvo que la licencia y la política de retención lo permitan expresamente.
- Guardar referencia estable, hash, proveedor, versión del normalizador y timestamps necesarios.
- La política de retención, borrado contractual, excepciones y tratamiento de evidencia personal sigue pendiente de aprobación. Append-only no significa retención ilimitada: cualquier excepción legal/contractual necesita procedimiento auditado que no permita mutación silenciosa.
- No asumir que el acceso público a una página autoriza almacenar o redistribuir su contenido.

## 8. Migración e integración futura

Antes de una migración:

- revisar nombres, tipos y relaciones contra el modelo real de jugadores canónicos;
- decidir el scope de afiliaciones (equipo/competición/temporada cuando corresponda);
- decidir cómo representar mappings heredados sin proveedor explícito;
- definir el proceso de aprobación y quién puede aprobar;
- definir retención/licencia;
- escribir preflight de colisiones y mappings ambiguos;
- añadir pruebas PostgreSQL de constraints, append-only, referencias de mismo scope y concurrencia;
- validar downgrade/rollback y estrategia de despliegue sin backfill;
- aprobar expresamente el esquema y cualquier carga inicial.

La primera integración, si se aprueba, será un reader read-only que entregue filas aprobadas a los resolvers puros. No habrá escritura desde el motor, ni conexión directa a proveedores, ni activación de features predictivas como parte de esa migración.

## 9. Gates de aceptación

El diseño solo estará listo para implementación cuando:

- [ ] Se haya confirmado el modelo canónico de jugador y sus relaciones.
- [ ] El scope de afiliación cubra correctamente transferencias, cesiones y competiciones.
- [ ] Se hayan definido permisos y flujo de aprobación/rechazo.
- [ ] La política de retención y licencia esté aprobada.
- [ ] Las correcciones/revocaciones tengan integridad de mismo namespace en DB y aplicación.
- [ ] Existan pruebas de reconstrucción `as-of`, conflicto, ID reciclado, evento futuro, revocación y concurrencia.
- [ ] Se haya aprobado explícitamente la migración y cualquier adquisición de datos.

**No se ha creado ninguna tabla ni migración de crosswalk. No se han cargado mappings reales.** Este documento cierra el diseño conceptual de la etapa offline; no declara completados los gates de persistencia ni autoriza avanzar a P1 operativo.


## 10. Hallazgos de revisión contra el modelo ORM actual (30 dic 2026)

Se contrastó el diseño con el árbol completo del repositorio y `backend/app/models.py` en el HEAD auditado. La revisión confirma un bloqueo de modelado que debe resolverse antes de diseñar una migración:

1. **No existe una entidad ORM canónica `Player` en el inventario actual.** El modelo `Team` sí existe, pero no hay tabla/modelo `players` al que pueda apuntar `canonical_player_id`. Los IDs de jugador canónicos usados por los resolvers offline son actualmente identificadores abstractos de contrato, no claves foráneas respaldadas por una entidad persistida.
2. **No existe todavía un catálogo canónico de jugador ni ciclo de vida.** Antes de añadir FK se debe decidir cómo se crea y consolida una persona/jugador canónico, cómo se representan IDs reciclados o perfiles duplicados y qué política evita que una propuesta de crosswalk cree implícitamente una entidad.
3. **El scope de afiliación actual (`canonical_player_id + sport`) no basta para todos los contextos.** Un jugador puede tener afiliación de club y selección nacional en periodos coincidentes, además de equipo filial/reserva, cesión o competición. No debe tratarse toda coincidencia temporal como conflicto global. La dimensión mínima de scope (por ejemplo, tipo de afiliación y/o competición) debe decidirse con casos reales de dominio antes de fijar constraints de exclusión.
4. **El modelo `Team.api_id` no puede servir como crosswalk histórico multi-proveedor.** Es un único entero por equipo/deporte, sin proveedor, intervalos, tiempo de conocimiento ni historial. Se mantiene como compatibilidad heredada, no como fuente para el reader bitemporal.

### Decisión de diseño pendiente

No se debe implementar aún `canonical_players`, tablas de crosswalk ni FKs de afiliación. Primero se requiere una especificación independiente de entidad canónica de jugador y de scopes de afiliación, con ejemplos explícitos para SOC y NBA. Después se podrán definir claves, constraints, migración y reader read-only.

Esta revisión es estática y no consultó ninguna base de datos, no cargó mappings, no llamó proveedores ni ejecutó backfills. No modifica el estado de P0: la resolución offline y sus pruebas están implementadas, pero la persistencia real sigue bloqueada por decisiones de dominio y aprobación.


## 11. Propuesta de resolución para el modelo canónico y afiliaciones

Esta propuesta reduce la ambigüedad sin convertir el diseño en una migración. Se debe validar antes de implementar:

### 11.1 Entidad canónica de jugador

- Tratar `Player` como **participante deportivo canónico**, no como un expediente de identidad civil.
- Cada entidad pertenece a un deporte (`sport`); su ID interno es estable y no depende de ningún proveedor.
- Mantener atributos de presentación mínimos y revisables (por ejemplo, nombre visible y estado del registro). No usar nombre, dorsal, fecha de nacimiento ni similitud textual como clave de unión.
- No almacenar datos personales innecesarios. Las diferencias de nombre/alias y los perfiles duplicados deben quedar como evidencia de revisión del crosswalk, no como heurística automática.
- La consolidación de dos perfiles canónicos debe ser un proceso auditado y versionado; no reutilizar ni reciclar IDs internos.

Esto permite que SOC y NBA compartan la infraestructura de identidad sin forzar que sus atributos, estadísticas o afiliaciones sean iguales.

### 11.2 Separar relación con el equipo de elegibilidad para un partido

Una sola afiliación temporal no representa correctamente todos los casos. En SOC pueden coexistir contrato con un club, cesión a otro, inscripción en una competición y convocatoria de selección nacional. En NBA también hay que distinguir roster, contrato/estado de plantilla y elegibilidad efectiva, sin inferir minutos o participación.

Por ello, el contrato futuro debe distinguir al menos:

- **Tipo de relación:** por ejemplo `club_roster`, `national_team`, `academy`, `reserve_team`, `loan_parent` y `loan_host`. La taxonomía final debe validarse con ejemplos de proveedores y competición.
- **Scope de competición:** una clave canónica de competición cuando la relación dependa de inscripción/registro específico; ausencia de scope significa relación general de equipo, no cobertura universal de toda competición.
- **Vigencia deportiva y conocimiento:** `valid_from`, `valid_to`, `recorded_at`, con la misma semántica bitemporal.
- **Evidencia y aprobación:** fuente, hash, revisión y eventos append-only.

La consulta que prepara contexto de un partido deberá incluir deporte, competición, instante de kickoff y equipo canónico esperado. Solo relaciones compatibles con ese contexto podrán acreditar la afiliación para ese partido. Si más de un equipo resulta elegible dentro del mismo contexto, se devuelve `conflict`; no se escoge el más reciente ni el que coincida por nombre.

### 11.3 Implicaciones para los resolvers offline

El resolver actual `resolve_player_team_affiliation` filtra por jugador y deporte y espera una única afiliación. Ese contrato es deliberadamente estricto, pero no puede representar simultaneidad legítima entre tipos de relación o competiciones distintas.

Antes de persistir afiliaciones reales, su siguiente versión deberá recibir un scope explícito (como mínimo competición y tipo de relación, o un objeto de contexto equivalente). El resultado debe separar:

- relación contractual/administrativa;
- roster o inscripción de competición;
- elegibilidad para el fixture objetivo.

No se debe considerar que una relación contractual demuestra que el jugador estaba convocado, alineado o disponible para jugar. Esas evidencias pertenecen a observaciones de roster/lineup y mantienen su propio cutoff temporal.

### 11.4 Casos de aceptación que deben probarse antes de migrar

1. Un jugador SOC inscrito en un club y convocado por una selección nacional en periodos coincidentes no genera conflicto si el fixture y el tipo de relación seleccionan un único contexto.
2. Un jugador cedido tiene relación histórica con el club de origen y relación deportiva con el club receptor; la elegibilidad se resuelve por competición y fecha, sin borrar la relación anterior.
3. Un jugador SOC aparece con equipo principal y equipo reserva: la resolución para un fixture del primer equipo no debe aceptar automáticamente la afiliación de reserva.
4. Una inscripción específica de competición no se extrapola a otra competición o temporada.
5. Una transferencia o cambio de equipo conocido después del feature cutoff no reescribe el conocimiento disponible antes del cutoff.
6. Dos relaciones aprobadas incompatibles para el mismo fixture/contexto producen `conflict` y bloquean la proyección.
7. En NBA, un jugador asignado entre equipo NBA y filial/desarrollo requiere scope y evidencia específicos; no se infiere que estar asociado al club matriz lo hace elegible para cualquier partido.

### 11.5 Decisión que sigue abierta

La propuesta no fija todavía la taxonomía final de tipos de relación ni el catálogo canónico de competiciones. Deben validarse contra fuentes reales y reglas de registro de SOC/NBA antes de definir enums, FK, índices de exclusión o migraciones. La ausencia actual de un modelo canónico de competición también impide inventar una FK de competición en esta etapa.

**Resultado:** hay una dirección de diseño concreta para continuar la revisión, pero todavía no existe autorización ni base suficiente para crear tablas, migraciones o mappings reales.


## 12. Ciclo de vida propuesto para Player canónico

Esta sección concreta el contrato de dominio sin crear todavía ORM, tabla, migración ni IDs reales. Su objetivo es evitar que un crosswalk de proveedor cree o fusione jugadores de forma implícita.

### 12.1 Identidad de dominio

- Player representa un participante deportivo identificable dentro de un deporte, no una identidad civil ni una persona global para todos los deportes.
- La clave canónica es interna, estable, opaca y no derivada de proveedor, nombre, dorsal, fecha de nacimiento ni atributos de presentación.
- El deporte forma parte del ámbito de identidad. No se asume que dos perfiles de deportes distintos sean la misma entidad.
- Los atributos descriptivos (nombre visible, alias, posición, nacionalidad, fecha de nacimiento si alguna fuente la ofrece) no son claves. No deben recopilarse ni persistirse salvo necesidad de producto, licencia y política de datos aprobadas.
- La ausencia de atributos o su discrepancia no autoriza una fusión automática.

### 12.2 Estados de ciclo de vida (propuesta, no enum implementado)

1. **proposed**: candidato creado por un flujo controlado, aún no elegible para features.
2. **active**: identidad canónica revisada y apta para recibir crosswalks aprobados.
3. **merged**: perfil absorbido por otro ID canónico mediante un evento de consolidación auditable; no se borra ni se reutiliza el ID antiguo.
4. **retired**: perfil desactivado por decisión administrativa sin sustitución conocida.
5. **quarantined**: evidencia contradictoria, duplicidad o riesgo de identidad; no puede alimentar features.

Solo active puede resolver a una identidad verificada para proyección de partido. proposed, merged, retired y quarantined deben producir un estado no utilizable o una resolución explícita de redirect auditado; nunca se deben convertir silenciosamente en active.

### 12.3 Creación, revisión y consolidación

- La creación de un perfil canónico requiere un flujo explícito con evidencia de origen, deporte, motivo y actor responsable.
- Un mapping de proveedor puede proponer un perfil, pero no crearlo ni activarlo como efecto secundario de la resolución.
- La aprobación del perfil y la aprobación del crosswalk son decisiones distintas; aprobar una no aprueba la otra.
- Los IDs canónicos son inmutables y no se reciclan.
- La fusión requiere evidencia revisada, motivo, actor, timestamp de conocimiento y referencia al ID superviviente.
- La fusión se registra como evento append-only. Las referencias históricas al ID absorbido no se reescriben físicamente; los lectores aplican el evento solo cuando el known_at lo permite.
- No se permite una cadena ambigua o cíclica de fusiones. La resolución de redirects debe terminar en exactamente un perfil activo; ciclos, múltiples supervivientes o destino no activo generan conflict/quarantined.
- Deshacer una fusión no elimina el evento original: requiere un evento correctivo posterior y una nueva revisión.

### 12.4 Separación de decisiones

Se deben mantener separadas cuatro aprobaciones:
- alta del perfil canónico;
- asociación de un ID externo de proveedor;
- corrección/revocación de esa asociación;
- fusión o retiro de perfiles canónicos.

Ninguna aprobación se hereda automáticamente de otra. La identidad canónica no acredita por sí sola afiliación, roster, convocatoria, titularidad ni disponibilidad.

## 13. Catálogo canónico de competición y resolución contextual

### 13.1 Entidades conceptuales

La palabra league que hoy existe en Match es un atributo operativo heredado y no debe reinterpretarse directamente como una clave canónica.

El futuro catálogo debe distinguir:
- **Competition**: competición estable del dominio (por ejemplo, una liga o torneo), con deporte y organizador cuando esté verificado.
- **Competition edition/season**: edición temporal concreta, con temporada/fechas y reglas propias.
- **Provider competition crosswalk**: asociación bitemporal entre namespace de proveedor, ID externo y competición/edición canónica.
- **Fixture context**: partido concreto con deporte, competición/edición, kickoff, participantes canónicos y rol local/visitante cuando aplique.

No se debe asumir que etiquetas iguales de proveedores distintos son la misma competición. Tampoco que un mismo ID externo conserve significado idéntico entre temporadas sin evidencia.

### 13.2 Contexto mínimo del resolver de afiliación

La consulta futura no debe ser solo (canonical_player_id, sport). Debe recibir un contexto explícito que incluya:
- canonical_player_id ya verificado;
- sport;
- competition_edition_id canónico, o estado explícito de competición desconocida;
- fixture_id interno y kickoff;
- expected_team_id canónico del lado del fixture;
- known_at/feature cutoff;
- clase de hecho que se intenta resolver: roster, inscripción, relación contractual/administrativa o elegibilidad documentada.

El resolver debe devolver estados separados por dimensión: identidad, relación/afiliación, cobertura de la fuente y elegibilidad contextual. Un verified en identidad no puede elevar automáticamente los demás estados.

### 13.3 Reglas de fail-closed

- Si no hay competición canónica cuando la regla de afiliación la requiere, resultado unresolved; no usar solo el nombre de la liga.
- Si el fixture no tiene equipos canónicos verificados, no proyectar afiliación a ese fixture.
- Si dos equipos son elegibles para el mismo jugador, fixture, clase de hecho y cutoff, devolver conflict.
- Si hay relaciones simultáneas en scopes distintos (por ejemplo club y selección), no hay conflicto hasta evaluar el fixture y la clase de hecho concretos.
- Una relación contractual no demuestra inscripción en una competición; inscripción no demuestra convocatoria; convocatoria no demuestra titularidad ni minutos.
- Una observación de lineup puede probar que una fuente reportó una alineación en su tiempo de conocimiento, pero no debe reescribir retrospectivamente el contrato o la afiliación.
- Los hechos conocidos después del cutoff quedan excluidos, incluso si describen una vigencia deportiva anterior.
- La falta de cobertura del proveedor debe ser distinguible de una ausencia confirmada de relación.

### 13.4 Matriz de escenarios que debe cubrir la especificación

| Caso | Contexto esperado | Resultado permitido |
|---|---|---|
| SOC: club + selección en fechas coincidentes | Fixture de club | Evaluar solo relación/inscripción compatible con club |
| SOC: mismo jugador convocado por selección | Fixture internacional | Evaluar scope de selección; no conflicto con el club por sí solo |
| SOC: cesión | Competición y fecha concretas | Origen y receptor conservados como relaciones distintas; elegibilidad solo con evidencia |
| SOC: primer equipo y reserva | Fixture de uno de los equipos | No extrapolar afiliación del otro equipo |
| SOC: inscripción por temporada | Edición concreta | No extrapolar a otra temporada/competición |
| NBA: roster/contrato | Fixture NBA | No inferir minutos, titularidad ni disponibilidad |
| NBA: asignación a equipo afiliado/desarrollo | Fixture del equipo correspondiente | Exigir relación y elegibilidad con scope y evidencia específicos |
| Cualquier deporte: movimiento conocido tras cutoff | Fixture histórico | Reconstruir solo lo conocido antes del cutoff |
| Cualquier deporte: dos equipos incompatibles en el mismo scope | Fixture y clase de hecho idénticos | conflict, sin escoger el más reciente |

### 13.5 Compatibilidad y transición

- No cambiar todavía Match.league, Team.api_id ni los resolvers existentes.
- El catálogo nuevo debe convivir inicialmente con las cadenas heredadas; no convertirlas en canonical IDs mediante una migración automática.
- La transición futura requiere crosswalks revisados, cobertura medida, reconciliación de fixtures y un reader read-only.
- El reader nuevo debe poder devolver unresolved, conflict, stale, insufficient_coverage y verified; solo el último estado, con todas las dimensiones necesarias verificadas, puede habilitar una proyección contextual.
- La migración de esquema se diseñará después de aprobar taxonomía, ciclo de vida, catálogo, permisos, retención/licencias y plan de rollback.

**Estado de esta especificación:** propuesta técnica para revisión. No fija enums definitivos, no crea claves ni tablas, no modifica código runtime y no autoriza migraciones o backfills.


## 14. Taxonomía candidata de hechos jugador-equipo y jugador-competición

Esta taxonomía es una propuesta de dominio para revisión; no es un enum aprobado. La regla central es modelar hechos con sujetos, objetos y semántica distintos, en vez de usar una única fila genérica de "afiliación" para todo.

### 14.1 Familias de hechos

| Familia candidata | Relación / objeto | Qué permite afirmar | Qué NO permite afirmar |
|---|---|---|---|
| `contractual_association` | Player ↔ Team | Existe una relación contractual/administrativa documentada | Registro en competición, roster activo, convocatoria o elegibilidad |
| `club_squad_membership` | Player ↔ Team | El jugador pertenece al grupo/plantilla del club según la fuente y el periodo | Inscripción en toda competición, titularidad o disponibilidad |
| `national_team_membership` | Player ↔ National Team | Relación con una selección en el scope temporal documentado | Convocatoria para un partido concreto ni participación |
| `academy_membership` | Player ↔ Academy Team | Pertenencia a una estructura de academia/formación | Elegibilidad para primer equipo o equipo reserva |
| `reserve_squad_membership` | Player ↔ Reserve Team | Pertenencia al equipo reserva/filial identificado | Elegibilidad automática para el primer equipo |
| `development_assignment` | Player ↔ Development/Affiliate Team | Asignación documentada a una estructura de desarrollo | Que el jugador esté habilitado para cualquier partido de la organización matriz |
| `loan_relationship` | Player ↔ Loan record con club parent y host | Cesión documentada, preservando club de origen y receptor | Que el receptor haya inscrito al jugador o que una competición lo declare elegible |
| `competition_registration` | Player ↔ Competition Edition (y, si aplica, Team) | Inscripción registrada para una edición concreta | Convocatoria, inclusión en lineup o minutos |
| `fixture_selection` | Player ↔ Fixture/Team | Selección/convocatoria reportada para el fixture y cutoff | Titularidad o participación efectiva |
| `fixture_lineup` | Player ↔ Fixture/Team + role | Alineación publicada/reportada (titular o suplente) | Minutos reales, salvo que exista una observación separada de participación |

Las familias pueden compartir infraestructura de eventos y procedencia, pero no deben compartir una semántica que convierta automáticamente un hecho en otro. En particular, `competition_registration`, `fixture_selection` y `fixture_lineup` tienen objetos y granularidad propios; no son simples variantes de contrato.

### 14.2 Cesiones y movimientos

La cesión debe representarse como una relación/evento compuesto que identifique, cuando la evidencia lo permita:
- jugador;
- club de origen (parent/lender);
- club receptor (host/borrower);
- inicio y fin de la cesión;
- competición/edición o restricciones documentadas;
- fecha en que WolfEdge conoció el hecho;
- fuente, estado de revisión y referencias a correcciones.

No crear dos afiliaciones genéricas que impliquen que ambos clubes son elegibles de forma equivalente. El club de origen puede conservar una relación contractual, mientras el receptor puede tener roster/registro deportivo; cada afirmación se evalúa por separado y la elegibilidad requiere evidencia específica. Si la fuente solo acredita "loan" sin aclarar el estado de registro o elegibilidad, mantener esos estados como desconocidos.

### 14.3 Scope y cardinalidad

- Las relaciones generales Player-Team se consultan por deporte, equipo, tipo de hecho, vigencia deportiva y cutoff de conocimiento.
- Los hechos de inscripción requieren `competition_edition_id`; si la fuente solo ofrece competición sin temporada/edición verificable, no se debe inventar la edición.
- Los hechos de fixture requieren `fixture_id` canónico y equipo del fixture; no se extrapolan a otros partidos.
- Los hechos de selección nacional se mantienen en su propio scope y no colisionan con una afiliación de club por coexistir temporalmente.
- Las asignaciones a academia, reserva o desarrollo identifican el equipo concreto; no se heredan por pertenecer a una organización matriz.
- Un conflicto solo existe entre hechos incompatibles para el mismo jugador, deporte, objeto/contexto, tipo de hecho y cutoff. La cardinalidad permitida debe documentarse por familia; no aplicar una exclusión global a todas las relaciones Player-Team.
- La ausencia de un hecho no prueba su negación, salvo que la fuente y su cobertura permitan registrar una ausencia confirmada con procedencia y cutoff propios.

### 14.4 Estados de evidencia independientes

Para cada fixture, mantener como mínimo:
1. identidad del jugador;
2. identidad del equipo/competición/fixture;
3. relación general o contractual;
4. roster/inscripción;
5. selección/lineup;
6. elegibilidad documentada;
7. cobertura y frescura de la fuente.

Cada dimensión debe poder ser `verified`, `unresolved`, `conflict`, `stale`, `insufficient_coverage` o `not_applicable`, según el contrato que se apruebe. `not_applicable` no debe usarse para ocultar ausencia de cobertura. Ningún estado positivo se hereda de una dimensión a otra.

## 15. Revisión humana, permisos y doble control

Propuesta mínima de separación de funciones, pendiente de decisión del propietario del dominio:

- **Contributor**: captura evidencia y propone perfiles/eventos; no aprueba sus propias propuestas.
- **Reviewer**: verifica namespace, fuente, vigencia, scope, contradicciones y cobertura; puede solicitar cambios o rechazar con motivo.
- **Approver**: autoriza que el evento revisado entre en el conjunto consultable; debe ser distinto del contributor.
- **Identity steward / administrator**: gestiona estados de perfiles canónicos y cuarentena; no puede convertir una identidad ambigua en activa sin evidencia y revisión.
- **Auditor**: lectura de eventos, decisiones, hashes y trazabilidad; sin permisos de mutación.

### 15.1 Casos que requieren doble aprobación

Se propone exigir dos aprobadores distintos, además del autor, para:
- fusionar dos perfiles canónicos;
- deshacer/corregir una fusión;
- cambiar un crosswalk aprobado que afecte a múltiples temporadas o fixtures históricos;
- resolver una colisión entre IDs externos reciclados;
- retirar o sustituir un mapping con impacto sobre datos ya usados por evaluaciones;
- modificar reglas de namespace o alcance que puedan cambiar la resolución de muchos registros.

Las altas ordinarias y mappings de bajo riesgo podrían usar un aprobador independiente, siempre que la evidencia sea suficiente y no existan conflictos. Un evento de riesgo elevado debe permanecer en cuarentena si no hay segundo aprobador disponible; nunca degradar silenciosamente el control.

### 15.2 Auditoría y separación de credenciales

- Registrar actor, rol efectivo, decisión, timestamp del servidor, motivo, evidencia/hash y versión del normalizador.
- No permitir que un mismo actor actúe como contributor y único approver de un mismo evento.
- Las correcciones y revocaciones deben crear nuevos eventos; los eventos históricos aprobados no se editan ni borran.
- Los permisos de lectura del motor son read-only y no incluyen aprobar, fusionar, corregir ni revocar.
- Las cuentas de servicio no pueden aprobar mappings ni perfiles.
- Las políticas de retención y borrado contractual deben tener un proceso auditado independiente; append-only no prevalece sobre obligaciones legales o licencias.

### 15.3 Decisiones aún necesarias

Antes de convertir esta propuesta en enums o tablas, el propietario debe confirmar:
- si Contributor/Reviewer/Approver serán roles separados o combinaciones con controles equivalentes;
- quién puede crear/activar/retirar perfiles canónicos;
- qué operaciones concretas exigen doble aprobación;
- qué evidencia y fuentes están permitidas para cada familia;
- qué retención, borrado y acceso exige cada licencia;
- qué estados deben bloquear completamente una feature o permitir solo contexto descriptivo.

**Estado:** propuesta documental. No hay permisos configurados, usuarios designados, workflow de aprobación ni cambios de runtime. No se han consultado proveedores ni se han creado mappings.


## 16. Revisión estática del límite entre resolvers offline y persistencia

Se revisaron `backend/app/engine/player_identity.py` y `backend/app/engine/team_identity.py` en el HEAD de staging. La implementación es deliberadamente pura/offline y conserva estas garantías:
- namespace exacto de proveedor/deporte/ID externo para crosswalks;
- intervalos semiabiertos y timestamps timezone-aware normalizados a UTC;
- cutoff estricto `recorded_at < known_at`;
- correcciones/revocaciones append-only con referencia a un evento anterior dentro del scope consultado;
- ausencia de fallback por nombres y resultado conflict ante más de un mapping activo.

La revisión confirma límites que el futuro reader debe respetar; no son defectos que deban corregirse introduciendo persistencia prematura:

1. **Aprobación:** los resolvers reciben filas que el caller declara cargadas desde una fuente aprobada, pero no filtran por `review_status` ni verifican actor/revisor. El reader deberá seleccionar exclusivamente eventos aprobados y comprobar que el perfil canónico está activo. No debe confiar en un dataset mixto.
2. **Ciclo de vida canónico:** el resolver de jugador valida que `canonical_player_id` sea entero positivo, pero no puede comprobar existencia, deporte ni estado del perfil porque no hay tabla Player. Esa validación corresponde al reader/FK futuro.
3. **Scope de afiliación:** el resolver actual filtra por `canonical_player_id + sport`; todavía no admite `relation_type`, edición de competición, fixture ni equipo esperado como scope. Mantenerlo offline y fail-closed; no conectarlo a features de partido hasta evolucionar y probar ese contrato.
4. **Unicidad de eventos:** la función detecta IDs repetidos dentro del conjunto de filas de scope consultado. La persistencia debe imponer la unicidad global de `event_id` y validar que las referencias de supersesión permanezcan dentro del namespace/familia correcta.
5. **Cobertura:** cero filas produce `unresolved`; no significa que la fuente haya confirmado ausencia de relación. El reader debe aportar estado de cobertura independiente y no traducir ausencia de datos en ausencia deportiva.
6. **Elegibilidad:** ni identidad verificada ni afiliación verificada prueban registro, selección, lineup, disponibilidad o elegibilidad para un fixture. Esas familias necesitan evidencia separada y sus propios cutoffs.

### Contrato mínimo del futuro reader read-only

Antes de entregar filas al resolver, el reader deberá:
- leer solo eventos aprobados, no rechazados, propuestos, revocados ni en cuarentena;
- validar perfil canónico activo y deporte coincidente;
- validar integridad de referencias y unicidad de eventos;
- preservar namespace, scope, vigencia deportiva y tiempo de conocimiento;
- devolver cobertura/frescura por separado de identidad y afiliación;
- rechazar o marcar conflict cualquier estado incoherente, sin reparar automáticamente;
- exponer solo los campos mínimos permitidos por licencia/retención.

**Conclusión:** no se identificó una razón para alterar ahora los resolvers puros. La siguiente modificación de runtime debe esperar a la aprobación del contrato de relación, al catálogo canónico, a la política de evidencia/licencia y a la decisión de permisos. Esta revisión fue estática; no ejecutó pruebas, no consultó DB ni proveedores y no cambió código.


## 17. Catálogo canónico de competiciones y ediciones

Esta sección define un modelo candidato, no aprobado ni implementado. Su objetivo es evitar que el campo histórico `Match.league` (texto libre) se trate como identidad estable de competición o temporada.

### 17.1 Entidades y responsabilidades

| Entidad candidata | Identidad / significado | No debe confundirse con |
|---|---|---|
| `Competition` | Competición estable a lo largo del tiempo (p. ej. una liga o copa) dentro de un deporte y organizador/ámbito definido | Temporada, edición, fase o proveedor |
| `CompetitionEdition` | Instancia temporal concreta de una Competition: temporada, torneo anual o edición identificable | Nombre de liga sin temporada |
| `CompetitionStage` | Fase/grupo/etapa dentro de una edición cuando la fuente y el producto necesiten esa granularidad | Competición independiente por defecto |
| `CompetitionTeamEntry` (opcional) | Participación de un equipo en una edición, con vigencia y evidencia | Identidad canónica del Team |
| `ProviderCompetitionCrosswalk` | Relación temporal entre ID externo y Competition canónica | Identidad canónica o alias visible |
| `ProviderEditionCrosswalk` | Relación temporal entre ID externo y CompetitionEdition canónica | Crosswalk de Competition |

Competition es la entidad estable; CompetitionEdition resuelve temporada/edición. CompetitionStage solo se crea si el dominio o las fuentes lo identifican de manera fiable y su granularidad es necesaria. No inventar fases para completar datos ausentes.

### 17.2 Identidad y namespace

La identidad canónica de Competition debe ser opaca, inmutable y scoped al deporte. El organizador/ámbito forma parte de la evidencia y del proceso de resolución; no usar solo el nombre normalizado como clave.

Un crosswalk externo se identifica por namespace exacto:
`provider + sport + entity_kind + external_id`, con `entity_kind` distinto para Competition y CompetitionEdition. Mantener:
- canonical_id;
- `valid_from/valid_to` (vigencia del mapping en el sistema/proveedor);
- `recorded_at` (cuándo WolfEdge conoció el mapping);
- fuente, hash/referencia de evidencia, revisión y estado;
- evento de corrección/revocación y `supersedes_event_id`.

Un mismo external ID puede ser reutilizado por un proveedor en periodos distintos solo si la fuente lo demuestra y los intervalos no se solapan. Dos IDs externos pueden apuntar a la misma entidad canónica si el proveedor documenta alias/variantes; no fusionar dos competiciones distintas solo por nombres parecidos. Los crosswalks de Competition y Edition nunca se mezclan.

### 17.3 Reglas para CompetitionEdition

- Cada edición pertenece exactamente a una Competition canónica.
- La edición debe tener una clave de temporada/torneo sustentada por evidencia, además de fechas opcionales de inicio/fin.
- La etiqueta de temporada es texto informativo, no clave global: `2026`, `2026-27`, `2026/2027` o una etiqueta del organizador pueden describir periodos diferentes.
- No inferir edición únicamente por año calendario ni por fecha de kickoff. NBA y otras ligas pueden cruzar años; copas y torneos pueden usar ventanas distintas.
- Una edición puede tener etapas/grupos, pero la etapa no sustituye la edición.
- Los solapamientos de fechas entre ediciones de la misma Competition pueden ser legítimos (fases, formatos, torneos especiales); conflicto requiere evidencia de que ambas filas representan la misma identidad/slot, no solo fechas solapadas.
- Si la fuente solo acredita Competition y no una edición, conservar la identidad de Competition y marcar edición como desconocida/no resuelta; no crear una edición sintética.

### 17.4 Integridad y cardinalidad candidatas

1. Un `CompetitionEdition` referencia una única Competition del mismo deporte.
2. Un crosswalk aprobado de Competition apunta a una Competition activa del mismo deporte; el de Edition apunta a una Edition activa cuya Competition/sport sean coherentes.
3. Para un mismo namespace, external ID y entidad, los mappings aprobados no pueden tener intervalos de vigencia solapados si apuntan a destinos distintos.
4. La unicidad del evento es global; la validación de supersesión conserva namespace, entity_kind y familia.
5. Una Competition puede tener muchas Editions; no asumir que cada proveedor usa el mismo identificador para ambas.
6. La participación de Team en Edition es un hecho temporal y con procedencia, no una propiedad permanente de Team.
7. No usar `Match.league` como FK implícita ni backfill automático basado en coincidencia textual.
8. Fixture debe referenciar CompetitionEdition cuando se haya resuelto con evidencia; CompetitionStage es opcional y debe pertenecer a esa misma Edition.

### 17.5 Resolución de fixtures y cutoff

La proyección de fixture debe transportar, como mínimo:
- sport;
- competition_id (si está resuelta);
- competition_edition_id o estado explícito `unknown/unresolved`;
- competition_stage_id opcional;
- fixture_id y kickoff;
- provider namespace y referencias de crosswalk;
- `known_at`/cutoff;
- estado de cobertura y revisión.

Si la feature necesita saber la edición y esta no está resuelta, debe abstenerse de usar esa dimensión contextual. No sustituirla por `Match.league` ni por el año del kickoff. Un mapping o corrección registrada después del cutoff no puede alterar una reconstrucción histórica.

### 17.6 Candidatos de aceptación para SOC y NBA

| Caso | Comportamiento esperado |
|---|---|
| Soccer, liga con temporadas 2026 y 2026-27 | Competition compartida; Editions separadas según evidencia oficial |
| Soccer, copa anual con fases | Una Edition; stages opcionales si son identificables |
| Soccer, competición continental y liga doméstica | Competition distintas aunque participe el mismo Team |
| NBA, temporada que cruza dos años | Una Edition con clave de temporada documentada; no dividir por año natural |
| NBA, torneo in-season dentro de temporada | Modelar como Competition/Edition separada solo si la identidad deportiva y fuente la tratan como competición diferenciada; no duplicar por branding sin evidencia |
| Proveedor cambia external ID entre temporadas | Crosswalk temporal nuevo; conservar historial y procedencia |
| Dos proveedores usan IDs diferentes para la misma edición | Crosswalks separados hacia una misma Edition solo tras revisión |
| Fuente sin season/edition ID | Competition puede resolverse; Edition permanece unknown/unresolved |

### 17.7 Migración y compatibilidad

La introducción futura del catálogo no debe cambiar silenciosamente el significado del campo legacy `Match.league`. La migración, si se aprueba, será aditiva:
- nuevas entidades y crosswalks con constraints/FK;
- `Match.competition_edition_id` nullable al principio;
- ninguna conversión automática de league strings;
- backfill solo por lotes acotados, con evidencia, métricas de cobertura y autorización separada;
- lectura dual temporal con discrepancias visibles;
- retirar dependencia legacy únicamente tras cobertura y gates aprobados.

**Estado:** diseño conceptual pendiente de aprobación de claves, jerarquía, granularidad de etapas, cardinalidades y fuentes. No se han creado tablas, migraciones, IDs ni mappings; no se han consultado proveedores ni ejecutado backfills.


## 18. Revisión del esquema actual frente al catálogo de competiciones

Revisión estática de `backend/app/models.py` en staging. No se modificó el modelo ORM.

### 18.1 Campos existentes y límites observados

| Modelo/campo actual | Estado observado | Límite para el catálogo canónico |
|---|---|---|
| `Match.sport`, `Match.league`, `Match.ext_id` | Sport + league string + external ID; constraint actual `UniqueConstraint(league, ext_id)` | El constraint no incluye sport ni provider. No equivale a namespace de fixture ni a FK de competición |
| `Team.api_id` | Nullable integer comentado como ID de API-Football; unique index por `sport, api_id` | No identifica proveedor explícitamente ni conserva historial/temporalidad |
| `FixtureStatsSync.league/season` | Strings para scope de sync | No FK ni identidad canónica de Competition/Edition |
| `HistoricalSyncState.competition/season` | Strings dentro de una clave única que sí incluye provider y sport | Adecuado como ledger operacional actual, no como catálogo canónico |
| `ModelPrediction.league/competition` | Campos string opcionales | Snapshot/etiqueta histórica, no identidad relacional |
| Catálogo `Competition/CompetitionEdition` | No existe modelo ORM observado | No hay identidad canónica persistida ni integridad referencial disponible |

### 18.2 Riesgos y tratamiento

1. **Colisión de fixtures entre namespaces:** la unicidad actual `(league, ext_id)` puede ser insuficiente si el mismo valor se reutiliza entre deportes, proveedores o competiciones. Antes de ampliar ingestión multi-provider, definir el namespace real del fixture y evaluar duplicados existentes; no cambiar el constraint a ciegas.
2. **Ambigüedad de Team.api_id:** el campo está documentado para API-Football. No reutilizarlo para IDs de otros proveedores ni convertirlo en crosswalk histórico. La solución futura debe ser una tabla/event stream de crosswalk namespaced.
3. **Strings operacionales:** `league`, `season` y `competition` cumplen funciones de etiqueta/ledger y no deben reinterpretarse como IDs canónicos sin migración explícita.
4. **Snapshots de predicción:** conservar el valor textual histórico puede ser útil para auditoría; añadir IDs canónicos no debe sobrescribir ni borrar la etiqueta/snapshot original.
5. **Backfill:** antes de crear FK, perfilar colisiones, valores vacíos, variantes de nombres, cambios de season labels y registros huérfanos. Todo backfill debe ser reversible, acotado, con dry-run, métricas de rechazo y autorización separada.

### 18.3 Gates antes de una migración

- Definir namespace canónico de fixture (provider, sport, external fixture ID y cualquier ámbito adicional requerido).
- Verificar si la constraint actual de Match representa una garantía de negocio o una limitación histórica del proveedor.
- Diseñar detección/retención de duplicados antes de cambiar unicidad.
- Determinar si Competition/Edition deben vincularse primero a Match o a un fixture/crosswalk separado.
- Definir snapshots temporales para evitar que una corrección de mapping altere evaluaciones históricas.
- Preparar migración aditiva con FK nullable, índices y constraints validados sobre datos existentes.
- Ejecutar primero en staging con fixtures sintéticos; no backfill real hasta autorización.

**Conclusión:** el ORM actual conserva etiquetas de competición/temporada y algunos IDs de proveedor, pero no un catálogo canónico multi-provider. La diferencia es una limitación de modelado, no una razón para alterar el esquema antes de aprobar namespace, lifecycle, licencia y migración. Esta revisión fue estática y no ejecutó SQL ni inspeccionó datos de producción.
## 19. Identidad canónica de fixtures y crosswalk multi-provider

El contrato detallado de fixtures queda definido en `docs/fixture-identity-contract.md`. Separa:

- ID canónico e inmutable del evento deportivo;
- ID externo del proveedor dentro de namespace provider/product + sport + entity kind + external ID;
- crosswalk bitemporal, revisado y append-only;
- snapshots/versiones de atributos (kickoff, equipos, competición/edición, estado y resultado).

La revisión estática encontró que `Match` usa unicidad `(league, ext_id)`, que la ingesta genérica puede reconciliar por equipos y kickoff ±14 horas sin persistir un crosswalk de proveedor, y que el upsert SOC puede actualizar kickoff/equipos en la fila actual. `FixtureStatsSync` tiene namespace de proveedor pero su constraint no incluye sport/product; el campo numérico `Match.fixture_id` tampoco contiene proveedor. Estos son límites del esquema actual, no autorización para cambiarlo.

El contrato define reprogramaciones, IDs reciclados, estados raw/canónicos, abandono/cancelación/awarded, correcciones de resultado, alias/fusiones y reconstrucción as-of. SOC/NBA tienen matriz de aceptación separada. Ninguna identidad se infiere por fuzzy matching ni por proximidad temporal.

**Estado:** diseño documental únicamente. No se ejecutó SQL ni se inspeccionaron filas reales; no se cambiaron ORM, constraints, migraciones, ingesta, resolvers o motores; no se consumieron APIs ni se hicieron backfills.
## 20. Compatibilidad de identidad de fixture con el resto del sistema

La auditoría transversal y la secuencia recomendada se detallan en `docs/fixture-identity-compatibility-audit.md`. Hallazgos principales:

- `Match.id` es la referencia local de OddsSnap, Prediction, ModelPrediction y ShadowPrediction; debe permanecer estable en la primera fase de cualquier migración.
- `TeamStat` usa team_id + numeric fixture_id sin provider; `FixtureStatsSync` usa provider + fixture_id, pero no incluye sport/product/entity_kind en su constraint.
- Las observaciones NBA son append-only y as-of por provider/game/team, pero aún no tienen crosswalk hacia Match/canonical fixture.
- OddsSnap es un único snapshot mutable por match/market, no un ledger de cuotas histórico.
- El settlement SOC copia el resultado actual de Match al shadow; una corrección posterior no debe alterar silenciosamente un settlement ya realizado.
- La heurística genérica de upsert por equipos/kickoff no constituye evidencia suficiente para unir proveedores.

La primera fase compatible debe conservar Match.id, añadir identidad/crosswalk por separado, resolver antes del upsert y mantener discrepancias en unresolved/conflict. Los merges no deben reescribir referencias históricas. La secuencia es perfilado autorizado → persistencia aditiva → reader read-only/dual-read → wiring shadow gradual → retirada legacy solo tras gates.

**Estado:** auditoría estática; sin inspección DB, SQL, runtime, ORM, migraciones, backfills ni llamadas a proveedores.
