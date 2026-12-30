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
