# WolfEdge — matriz de pruebas sintéticas para evidencia SOC/NBA

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** especificación de pruebas; no ejecutada, no implementada y sin migración.

## 1. Propósito

Convertir los gaps de evidencia y temporalidad de SOC/NBA en casos deterministas que puedan ejecutarse sin proveedor, red, credenciales ni históricos reales. La matriz separa:
- evidencia de resultado final;
- correcciones posteriores;
- correcciones de box score;
- identidad/crosswalk;
- disponibilidad temporal;
- decisiones de evaluación.

Los tests no deben codificar como «oficial» una fuente no aprobada ni elegir precedencia entre proveedores sin decisión de dominio.

## 2. Principios de test

1. Usar fixtures sintéticos con IDs y timestamps explícitos; no depender del reloj.
2. Usar al menos dos proveedores ficticios para representar concordancia y conflicto, sin nombrar uno como preferido.
3. Mantener `provider_published_at` (si existe) separado de `captured_at`; nunca sustituir el primero por el segundo.
4. Toda consulta as-of debe seleccionar primero la última versión conocida dentro del namespace completo y después aplicar estado/fecha; una corrección no puede resucitar una versión obsoleta.
5. Los eventos originales son inmutables. Una revisión crea un nuevo evento que referencia el anterior.
6. Si fixture identity, status, finality o tipo de resultado es ambiguo, el lector devuelve unresolved/conflict y el evaluador se abstiene.
7. SQLite y PostgreSQL deben producir el mismo resultado lógico, normalizando únicamente diferencias de representación de tipos/fechas del driver.
8. No incluir pruebas que dependan de proveedor real ni fixtures históricos descargados.

## 3. SOC — casos de resultado

| ID | Preparación | Resultado esperado |
|---|---|---|
| SOC-R01 | Match final con marcador y evidencia exacta vinculada | Reader puede devolver resultado elegible según política aprobada |
| SOC-R02 | Match final sin ResultObservation | Unresolved; no derivar evidencia desde Match actual |
| SOC-R03 | Estado scheduled/live/postponed/suspended | No elegible como resultado final |
| SOC-R04 | Un marcador o periodo incompleto | Unresolved; no completar con cero |
| SOC-R05 | Dos proveedores concuerdan en fixture/score | Conservar ambas observaciones; resolución según policy version |
| SOC-R06 | Dos proveedores discrepan | Conflict; no elegir silenciosamente una |
| SOC-R07 | Corrección capturada después del primer settlement | Original-as-known sin cambio; latest-approved solo cambia tras revisión |
| SOC-R08 | Corrección capturada antes del primer settlement | Resolver con versión elegible al cutoff y dejar lineage |
| SOC-R09 | Crosswalk revocado o reasignado después | Invalidar asociación vigente; no trasladar settlement automáticamente |
| SOC-R10 | Marcador de tiempo reglamentario vs prórroga/penaltis | Preservar periodos/tipo; no decidir 1X2 hasta política de mercado explícita |
| SOC-R11 | Abandoned/awarded/forfeit | Mantener status/tipo distinto; abstenerse hasta regla aprobada |
| SOC-R12 | Retry del mismo payload/hash | Idempotente; no duplicar observación/evento |
| SOC-R13 | Mismo namespace+fixture+version key con payload distinto | Conflicto de integridad, no overwrite |
| SOC-R14 | Captured_at igual al cutoff | Excluir si la regla es estrictamente anterior |
| SOC-R15 | Published_at desconocido pero captured_at conocido | No afirmar que la fuente era públicamente conocida antes; etiquetar limitación |

## 4. NBA — casos de resultado y box score

| ID | Preparación | Resultado esperado |
|---|---|---|
| NBA-R01 | Dos team rows recíprocas, final y mismo fixture/date | Par elegible si crosswalk aprobado |
| NBA-R02 | Falta una de las dos filas | Unresolved; no inferir puntos del oponente |
| NBA-R03 | Dos filas no recíprocas o IDs de equipo iguales | Conflict/invalid |
| NBA-R04 | Observación posterior al cutoff | Invisible para el reader as-of |
| NBA-R05 | Corrección tardía de puntos de box score | Nueva observación; original-as-known intacto |
| NBA-R06 | Corrección tardía de status/date | Seleccionar última versión conocida antes de filtrar; no resucitar versión final antigua |
| NBA-R07 | Resultado final con overtime | Preservar periodo/score final; reglas de mercado explícitas |
| NBA-R08 | Postponed/cancelled/suspended/forfeit | No tratar como final ordinario |
| NBA-R09 | Corrección de box score sin cambio de ganador | Actualizar vista de box score aprobada, no inventar revisión de winner |
| NBA-R10 | Corrección de score que cambia ganador | Nueva revisión de resultado; settlement original intacto |
| NBA-R11 | Provider game ID sin crosswalk interno verificado | Abstenerse; no asociar por nombres/fecha/score |
| NBA-R12 | Dos proveedores con game IDs distintos apuntan al mismo fixture | Solo unir tras crosswalk aprobado y único |
| NBA-R13 | Conflicto entre proveedores | Preservar ambas observaciones y abrir conflicto |
| NBA-R14 | Venue ausente o conflictivo | No habilitar home/away, winner/spread/total ni home-court |
| NBA-R15 | Pares con fechas o observed_at incompatibles | Rechazar el par |

## 5. Invariantes compartidos

- `original_as_known(prediction_id)` devuelve exactamente la observación y regla usadas en el primer settlement, aunque aparezcan correcciones.
- `latest_approved(prediction_id)` solo cambia mediante una revisión aprobada; nunca por actualización directa de Match.
- `known_at`/captured timestamp de cada evento es monotónico en el lineage; timestamps del proveedor no sustituyen timestamps de captura.
- No hay self-approval para correcciones de identidad o cambios que alteren labels ya evaluados.
- Una corrección de crosswalk puede invalidar una asociación, pero no reubica predicciones ni reescribe sus snapshots.
- La ausencia de evidencia es un estado explícito, no un empate, 0-0, cancelación o derrota.
- La política de settlement queda versionada en cada evento; cambios de regla no mutan evaluaciones anteriores.
- Los reportes exponen por separado original-as-known y latest-approved, con conteos de conflictos y abstenciones.

## 6. Pruebas de leakage para evaluadores

### SOC
- Crear un fixture histórico elegible y una observación/corrección capturada después del kickoff; verificar que no se incorpora a features pregame.
- Cambiar el marcador actual de Match después del primer settlement; verificar que el label original-as-known permanece igual.
- Insertar una corrección de identidad posterior que hace ambiguo el fixture; verificar que el evaluador no lo asocia a otro Match.
- Incluir un fixture final en Match sin evidencia; verificar que no se cuenta como label evaluable.

### NBA
- Insertar una versión de box score conocida antes del cutoff y una corrección después; el reader as-of anterior debe devolver la primera.
- Corregir game_date/status después del cutoff; el reader no debe resucitar la versión antigua.
- Mantener dos proveedores con mismo game ID textual; verificar aislamiento por provider namespace.
- Introducir un game ID sin crosswalk y un venue inferible solo por orden de filas; ambos deben producir abstención.
- Cambiar box score después del settlement sin cambiar el ganador; no generar una revisión de resultado.

## 7. Matriz de compatibilidad de storage

Ejecutar cada invariant crítico en SQLite y PostgreSQL:
- timestamp timezone-aware en entrada pública;
- timestamp naive recuperado por SQLite y normalizado como UTC solo en la capa de storage;
- JSON null y SQL NULL;
- idempotencia bajo dos workers concurrentes;
- bloqueo de filas y retry tras liberación;
- unique namespace+external ID;
- foreign keys/referencias de revisión y settlement.

No relajar tipos públicos solo para acomodar SQLite. La normalización de almacenamiento debe estar encapsulada y probada.

## 8. Criterios de aceptación antes de implementar writer

- [ ] Política de resultado SOC aprobada por mercado (regulación, prórroga, penaltis, abandono/awarded).
- [ ] Política NBA aprobada para final/overtime y separación box score vs resultado.
- [ ] Fuentes, namespace, publicación/captura, licencia y retención aprobados.
- [ ] Precedencia/conflict resolution y reviewer/approver aprobados.
- [ ] Crosswalk NBA fixture aprobado, venue como evidencia separada.
- [ ] Tests unitarios sintéticos pasan en SQLite.
- [ ] Tests de concurrencia/equivalencia pasan en PostgreSQL.
- [ ] Reader read-only revisado antes de cualquier writer o migración.
- [ ] CI verde en el SHA exacto que contenga los cambios de código/tests.
- [ ] Backfill, proveedor y ejecución con datos reales autorizados por separado.

## 9. Fuera de alcance

Esta especificación no:
- selecciona proveedor ni declara una fuente oficial;
- fija una precedencia entre feeds;
- define la semántica final del mercado SOC 1X2 ni mercados NBA;
- añade ORM, schema, migraciones, endpoints, scheduler o UI;
- ejecuta evaluaciones, backfills, proveedores o descargas;
- autoriza activación de modelos, apuestas/stakes, merge o deploy.

**Estado:** especificación de tests para revisión. No hay cambios runtime ni de datos.
