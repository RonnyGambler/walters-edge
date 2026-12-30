# WolfEdge — identidad de equipos y afiliación temporal de jugadores

**Fecha:** 30 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** resolución pura/offline implementada; sin persistencia ni integración operativa.

## 1. Propósito

Separar tres preguntas que no deben resolverse con una misma unión:

1. ¿Qué equipo canónico representa un ID de equipo de un proveedor?
2. ¿Qué jugador canónico representa un ID de jugador de un proveedor?
3. ¿A qué equipo pertenecía ese jugador en el instante histórico relevante?

Un ID externo no es global: siempre se interpreta dentro del namespace del proveedor y del deporte. Los nombres son atributos de presentación y revisión, nunca claves automáticas de unión.

## 2. Identidad de equipo

`resolve_team_identity` recibe filas de crosswalk con:

- `provider`, `sport`, `provider_team_id`;
- `canonical_team_id` (ID interno de `Team.id`);
- `valid_from`, `valid_to` opcional;
- `recorded_at`.

La resolución es bitemporal:

- `identity_valid_at`: instante del dominio deportivo al que aplica la identidad;
- `known_at`: corte de conocimiento de WolfEdge.

Solo se consideran filas registradas estrictamente antes de `known_at` y vigentes en `identity_valid_at`. Exactamente una coincidencia produce `verified`; ninguna produce `unresolved`; dos o más producen `conflict`, incluso si apuntan al mismo equipo. Intervalos inválidos y timestamps sin zona horaria se rechazan.

## 3. Afiliación jugador-equipo

`resolve_player_team_affiliation` recibe:

- `canonical_player_id`, que debe proceder de una identidad de jugador ya verificada;
- `sport`, `canonical_team_id`;
- `valid_from`, `valid_to` opcional y `recorded_at`.

Los traspasos se representan con intervalos no solapados. Una única afiliación válida devuelve `verified`; ninguna devuelve `unresolved`; varias devuelven `conflict`. No se deduce afiliación a partir del nombre, de una noticia ni de una observación aislada de alineación. La competición, cesión y otros matices contractuales podrán requerir una dimensión adicional antes de persistir datos reales.

## 4. Tiempo y evidencia

Ambos resolvers usan límites semiabiertos `[valid_from, valid_to)`. `recorded_at` debe ser estrictamente anterior a `known_at`; por tanto, una corrección incorporada después del corte no puede reescribir retrospectivamente lo que WolfEdge sabía. Todos los timestamps deben incluir zona horaria.

Los resultados son evidencia de resolución, no evidencia de que el proveedor sea correcto ni de que la fuente cubra toda la carrera del jugador/equipo. La falta de fila nunca se convierte en una identidad por aproximación.

## 5. Relación con el esquema actual

La tabla `teams` tiene actualmente `sport` y un único `api_id`, con unicidad por deporte/ID. Esto sirve como asociación actual simplificada, pero no conserva por sí solo:

- proveedor explícito si se añaden fuentes distintas de API-Football;
- vigencia histórica de un ID externo;
- cuándo se conoció o corrigió la asociación;
- evidencia/revisión del crosswalk.

Por eso estos resolvers no leen ni escriben `Team.api_id` y no cambian su semántica. Tampoco se añade una tabla ni migración en esta etapa.

## 6. Límites de integración

- Sin SQL, ORM, HTTP, llamadas a proveedores ni escritura de datos.
- Sin fuzzy matching, alias, nombres, dorsales ni heurísticas.
- Sin crear jugadores/equipos canónicos ni aprobar crosswalks.
- Sin migración, backfill, consumo de créditos o adquisición histórica.
- Sin conexión a `Data.players()`, `WaltersCore`, motores, scheduler, shadow collection, Top 5 o live.
- No modifica el mapping NBA ni desbloquea su shadow collection.
- Las observaciones ambiguas se mantienen unresolved/conflict y no entran en features.

## 7. Pruebas

Las pruebas offline cubren identidad exacta, ausencia, namespaces, corte bitemporal, límites de intervalos, traspasos, solapamientos, IDs inválidos y timestamps naive. La ejecución CI debe atribuirse al SHA exacto del commit que incorpore estos archivos.


## 8. Correcciones append-only y tiempo de conocimiento

Los tres resolvers admiten ahora eventos de crosswalk versionados sin reescribir la fila anterior:

- cada mapping corregible puede llevar un `event_id` único;
- un mapping posterior puede declarar `supersedes_event_id` para retirar el evento anterior a partir de su propio `recorded_at`;
- un evento `event_type="revoke"` puede retirar una asociación sin reemplazo;
- el evento de corrección/revocación solo afecta a consultas cuyo `known_at` sea posterior a su `recorded_at`;
- si la corrección aún no era conocida en el cutoff, la resolución conserva el mapping anterior;
- si quedan dos mappings activos que aplican al mismo instante, se devuelve conflict; no se elige por orden.

Esto resuelve una limitación importante del primer contrato: un simple `recorded_at` filtraba mappings futuros, pero no podía representar que un mapping antiguo dejó de ser el conocimiento vigente tras una corrección posterior. La semántica de eventos permite preservar ambas versiones y reconstruir lo que WolfEdge sabía en cada cutoff.

Los IDs de evento deben ser únicos dentro del namespace consultado. Toda corrección o revocación debe apuntar a un `event_id` existente dentro del mismo namespace y registrado antes que el evento nuevo; referencias ausentes, cruzadas o cronológicamente imposibles fallan cerradas. Las filas de revocación deben conservar proveedor/deporte/ID de origen (o jugador canónico/deporte en afiliaciones) para que no puedan retirar mappings ajenos. Los tres resolvers exigen explícitamente el objetivo de una revocación. Aún no hay persistencia, migración ni proceso de aprobación; la forma de almacenar y revisar estos eventos sigue siendo una decisión pendiente antes de cualquier mapping real.


## 9. Scope de afiliación: limitación explícita y evolución requerida

El resolver offline actual filtra afiliaciones por `canonical_player_id + sport` y devuelve conflicto si encuentra más de una relación temporal aplicable. Esto es seguro frente a una selección arbitraria, pero es insuficiente para representar simultaneidad legítima entre club, selección nacional, equipo reserva, cesión o inscripciones de competiciones distintas.

Por tanto:

- El comportamiento actual se conserva como **fail-closed provisional**; no debe interpretarse como un modelo completo de afiliación deportiva.
- Antes de persistir crosswalks o utilizar la afiliación para un fixture, la consulta deberá incluir el contexto del partido: deporte, competición, kickoff y equipo canónico esperado.
- La futura relación deberá distinguir tipo de relación (por ejemplo, roster de club, selección, academia/reserva, club cedente o receptor) y, cuando corresponda, scope de competición.
- Relación contractual, inscripción/roster y elegibilidad para un fixture son hechos distintos. Una relación contractual no demuestra convocatoria, titularidad, minutos ni disponibilidad.
- Los eventos de afiliación conservarán vigencia deportiva y tiempo de conocimiento; las correcciones posteriores no pueden reescribir un feature cutoff anterior.
- Los conflictos solo se evalúan dentro del mismo contexto de resolución. Relaciones simultáneas compatibles en scopes distintos no deben producir un conflicto global; dos equipos incompatibles para el mismo fixture sí deben bloquear la proyección.

Casos mínimos antes de una futura migración: club + selección simultáneos; préstamo entre club de origen y receptor; equipo principal + reserva; registro por competición/temporada; movimiento conocido después del cutoff; y asignación NBA a equipo afiliado/desarrollo.

La propuesta detallada y sus gates están en `docs/player-identity-persistence-design.md`, secciones 10 y 11. No se modifica todavía la firma del resolver ni se crea esquema: primero deben validarse taxonomía, catálogo de competiciones y ejemplos de datos reales permitidos.


## 10. Lifecycle canónico y contexto de competición

La evolución del resolver provisional debe seguir la especificación de las secciones 12 y 13 de `docs/player-identity-persistence-design.md`:

- Player será un participante deportivo canónico con ID estable, no reciclable y separado por deporte.
- Alta, activación, crosswalk, corrección y fusión son decisiones auditables independientes.
- Los perfiles propuestos, fusionados, retirados o en cuarentena no se pueden usar como identidad activa sin una resolución explícita y revisada.
- Competition y su edición/temporada deben distinguirse de la cadena heredada Match.league.
- La afiliación para un fixture se evalúa con jugador, deporte, edición de competición, kickoff, equipo esperado, clase de relación y known_at.
- Identidad, afiliación, cobertura de fuente y elegibilidad son estados separados. No inferir roster, convocatoria, titularidad, minutos ni disponibilidad desde una relación contractual.
- No cambiar la firma del resolver actual, el esquema ni la semántica de Match/Team en esta fase.

Estos puntos son propuesta de dominio pendiente de revisión; no son enums ni contratos runtime aprobados.


## 11. Taxonomía y control de revisión propuestos

La especificación detallada está en las secciones 14 y 15 de `docs/player-identity-persistence-design.md`. La taxonomía candidata separa relación contractual, pertenencia a roster de club/selección/academia/reserva/desarrollo, cesión, inscripción por edición de competición, selección para fixture y lineup. Cada familia tiene un objeto y una fuerza probatoria distintos; ninguna acredita automáticamente las siguientes.

La cesión conserva club de origen y receptor como relaciones diferenciadas, pero no implica elegibilidad automática para ninguno. La inscripción se vincula a una edición de competición; selección y lineup se vinculan al fixture. Los conflictos se evalúan dentro del mismo contexto, tipo de hecho y cutoff, no globalmente por jugador/deporte.

Se propone separar Contributor, Reviewer, Approver, Identity steward y Auditor, impedir autoaprobación y exigir doble control para fusiones, colisiones de IDs reciclados y correcciones de alto impacto. Son controles propuestos, no roles ni permisos implementados.

**Estado:** taxonomía y controles documentados para revisión. No son enums aprobados, no alteran la firma de los resolvers y no autorizan persistencia ni datos reales.


## 12. Competición canónica y edición

El diseño detallado está en la sección 17 de `docs/player-identity-persistence-design.md`. Se proponen entidades separadas `Competition`, `CompetitionEdition` y, solo cuando sea necesario, `CompetitionStage`; los crosswalks de proveedor para Competition y Edition tienen namespaces y tipos de entidad distintos.

Una Edition pertenece a una Competition y debe basarse en evidencia de temporada/torneo; no se infiere por año de kickoff ni por el texto legacy `Match.league`. Los IDs externos pueden cambiar o ser reutilizados en periodos diferentes, por lo que el mapping es temporal y bitemporal. Si solo se resuelve Competition, Edition permanece explícitamente unknown/unresolved.

El fixture debe conservar el cutoff de conocimiento y el estado de cobertura. El campo `Match.league` no se convierte implícitamente en FK y no se propone backfill automático. La migración futura sería aditiva, con FK nullable y backfill acotado sujeto a autorización independiente.

**Estado:** modelo candidato para revisión; sin enums aprobados, tablas, migraciones, IDs ni mappings reales.
