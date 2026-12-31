# WolfEdge — contrato propuesto de identidad de fixture y venue NBA

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** diseño de dominio pendiente de aprobación; no implementado.

## 1. Problema observado

El motor NBA experimental consume observaciones identificadas por `provider + provider_game_id + provider_team_id`, pero la colección shadow necesita resolver cada juego del proveedor hacia un `Match` interno exacto.

El modelo `Match` actual tiene `sport`, `league`, `ext_id`, `kickoff`, `neutral` y un `fixture_id` nullable descrito como ID de API-Football. No existe un campo NBA dedicado ni un crosswalk genérico de fixture proveedor↔fixture canónico. La restricción actual `UniqueConstraint("league", "ext_id")` tampoco expresa por sí sola el namespace completo provider/product/sport/entity-kind.

El modelo `NBATeamGameObservation` guarda proveedor, game ID, team IDs, game date, observed_at, status y box-score fields; no guarda venue, home/away ni neutral-site evidence. Por tanto, la evaluación NBA actual ordena equipos de forma determinista pero arbitraria y mantiene home-court neutral. No se debe inferir localía por orden de IDs, nombres, calendario ni ubicación.

## 2. Identidad namespaced propuesta

Clave externa completa:

`provider / product / sport / entity_kind / external_id`

Para fixture NBA:
- provider: proveedor explícito (no valor inferido);
- product: API/producto/endpoint o feed con semántica documentada;
- sport: `NBA` o el código canónico aprobado;
- entity_kind: `fixture` / `game`;
- external_id: ID estable opaco del proveedor, conservado como string.

La identidad local se resuelve a un `canonical_fixture_id` y opcionalmente al `Match.id` existente. No convertir IDs entre proveedores ni asumir que un mismo número identifica el mismo juego en distintos feeds.

## 3. Crosswalk append-only

Propuesta conceptual para un registro de correspondencias:
- `crosswalk_id`, canonical fixture ID, Match ID nullable;
- namespace externo completo e ID externo opaco;
- `valid_from/valid_to` y `recorded_at/revoked_at`;
- estado `proposed / verified / rejected / revoked`;
- source reference, payload hash, método de resolución y versión;
- reviewer/approver y reason code para cambios de alto impacto;
- referencia `supersedes` a la asociación corregida, sin borrar la anterior.

Invariantes:
1. Un external fixture dentro del mismo namespace no puede apuntar simultáneamente a dos fixtures canónicos vigentes.
2. Un fixture canónico no puede tener dos IDs del mismo namespace vigentes salvo relación explícita y documentada (p. ej. alias del proveedor).
3. La resolución exige estado verificado, temporalidad válida y scope deportivo/competición compatible.
4. Una corrección/revocación no reescribe predicciones históricas; invalida la vista vigente y genera revisión.
5. Conflictos, ambigüedad o ausencia de cobertura producen abstención.

## 4. Reglas de matching y aprobación

- Preferir IDs explícitos de fuente y relaciones documentadas.
- No hacer auto-match por nombres de equipos + fecha + marcador. Esos atributos pueden ayudar a revisar candidatos, nunca constituyen prueba suficiente.
- No usar un Match de otro deporte o competición/edición por similitud textual.
- No asociar un fixture si los dos provider_team_id no corresponden a los equipos internos verificados para ese Match.
- Los cambios de identidad requieren revisión independiente; no permitir self-approval en producción.
- Conservar estados de cobertura: complete, partial, empty_unknown, not_covered, provider_error, identity_conflict. Ausencia de filas no significa que el proveedor no cubra el fixture.

## 5. Venue, home/away y neutral site

Contrato separado del crosswalk:
- `venue_status`: `verified_home_away / verified_neutral / unknown / conflict`;
- provider namespace y source reference;
- `home_provider_team_id`, `away_provider_team_id` cuando la fuente lo defina;
- `venue_id`/arena y `neutral_site` nullable;
- `published_at`, `observed_at`, `valid_from/valid_to`, payload hash y normalizer version;
- fixture/canonical identity a la que aplica.

Reglas:
- Un partido neutral no se transforma en localía ordinaria.
- `Match.neutral` legacy no se considera evidencia suficiente si no se conoce su fuente/temporalidad.
- Si home/away contradice el Match o cambia por corrección de calendario, abstenerse y revisar identidad/venue.
- El parámetro de home-court del modelo permanece en cero hasta disponer de venue validado as-of y evaluación OOS incremental.
- No inferir ventaja de cancha a partir de la ciudad, equipo listado primero, arena habitual ni orden de box-score.

## 6. Fechas, estados y correcciones

- Conservar hora programada, hora real si se conoce, zona horaria y timestamp de observación.
- Reprogramaciones, postponements, cancellations, suspensions y doubleheaders requieren versionado; no sobreescribir la historia de lo conocido.
- El kickoff/tipoff usado para cutoff debe ser la versión conocida en el momento de la predicción, no solo la fecha actual del calendario.
- Los resultados finales deben seguir el contrato de evidencia de settlement y distinguir regulation/overtime cuando el mercado lo requiera.
- Correcciones posteriores de game ID, equipos, venue o marcador producen eventos de revisión, no mutaciones silenciosas.

## 7. Flujo NBA shadow propuesto

1. Leer un Match NBA elegible en una ventana explícita.
2. Resolver crosswalk verificado dentro de namespace exacto.
3. Resolver ambos equipos por crosswalk del mismo proveedor/scope.
4. Resolver venue/home-away con evidencia as-of; si desconocido, solo permitir tarea neutral de puntos si los demás datos cumplen.
5. Verificar dos filas recíprocas de box score, estado final y versiones conocidas antes del cutoff.
6. Calcular inputs/forecast versionados y guardar snapshots de provenance.
7. No escribir predicción live, stake ni recomendación.
8. Si falla identidad, venue cuando sea requerido, cobertura o temporalidad, registrar reason code y abstenerse.

## 8. Migración y compatibilidad

- Mantener `Match.fixture_id` como campo legacy API-Football durante la transición; no reutilizarlo como ID NBA.
- No cambiar la unicidad de Match ni añadir columnas sin una migración aditiva y análisis de colisiones.
- Introducir crosswalk y venue evidence como tablas nuevas solo tras aprobación de dominio, provider/license, constraints y plan de rollback.
- No inferir ni backfill de mappings históricos automáticamente.
- Primera implementación admisible tras aprobación: reader read-only y validador de mappings sintéticos; sin collector ni scheduler activo.
- Cualquier carga real de historial requiere presupuesto, autorización, licencia y límites de ventana separados.

## 9. Matriz de aceptación

| Caso | Resultado |
|---|---|
| Namespace exacto y mapping verificado | Resolver fixture |
| Mismo external ID en otro proveedor | No colisiona ni se fusiona |
| Mapping ausente | Abstenerse |
| Mapping ambiguo o duplicado | Conflicto; abstenerse |
| Equipos no recíprocos | Rechazar par |
| Deporte/competición incompatible | Rechazar mapping |
| Venue desconocido | Sin home-court; no evaluar mercado home/away |
| Neutral site verificado | Conservar neutralidad; no asignar localía |
| Corrección de game ID | Nueva revisión append-only |
| Tipoff reprogramado | Usar versión temporal correcta para cada cutoff |
| Resultado corregido | Revisión según ledger de evidencia; no overwrite |

## 10. Gates

- [ ] Aprobar canonical fixture identity y namespace.
- [ ] Elegir proveedor/producto y revisar cobertura, licencia y retención.
- [ ] Aprobar workflow de crosswalk, revisión y revocación.
- [ ] Aprobar evidencia de venue/home-away/neutral y temporalidad.
- [ ] Diseñar constraints e índices contra colisiones.
- [ ] Crear tests sintéticos de duplicados, cross-provider, corrección, neutral site, reprogramación y mapping conflictivo.
- [ ] Implementar reader read-only antes de cualquier ingesta.
- [ ] Autorizar por separado proveedor, backfill, scheduler y ejecución real.

## 11. Estado

Diseño documental. No se cambió ORM, schema, migraciones, Match, NBA observations, provider adapter, reader, collector, scheduler, model, calibration, UI, stakes o deployment. No se llamaron proveedores, no hubo backfill ni gasto.
