# Gate F3a.5 — auditoría de procedencia y conflictos API-Football (Soccer)

Fecha: 2026-12-31

## Resultado

Se completó una auditoría estática de la ruta Soccer de API-Football y se añadió una política pura, fail-closed y solo de auditoría para clasificar vínculos existentes/propuestos de `Team.api_id`.

Archivos nuevos:
- `backend/app/providers/odds/api_football_team_link_audit.py`
- `backend/tests/test_api_football_team_link_audit.py`

No se conectó el helper al pipeline y no se cambió el writer legacy.

## Hallazgos verificados en staging

1. `ApiFootball._fixture()` conserva `fixture_id`, `home_api_id` y `away_api_id` junto a nombres y resultado.
2. `pipeline.ingest_results()` crea/actualiza `Match` usando `ext_id="af-{fixture_id}"`, y luego llama `_link_api_team()` para ambos equipos.
3. `pipeline.attach_fixtures()` resuelve equipos mediante `team_for(db, "SOC", nombre)` antes de adjuntar `fixture_id`, y vuelve a llamar `_link_api_team()`.
4. `_link_api_team()` solo asigna el ID entrante cuando `Team.api_id` está vacío. Si ya contiene otro ID, conserva el valor sin emitir conflicto ni telemetría. Por tanto, un ID preexistente incorrecto puede quedar silenciosamente retenido.
5. `Team.api_id` tiene índice único por deporte y está comentado como ID de API-Football, pero no almacena método de resolución, fixture de evidencia, fecha de verificación ni historial de cambios.
6. `names.best_match()` usa limpieza textual, similitud SequenceMatcher y umbral 0.72; además fuerza score mínimo 0.85 cuando un nombre contiene al otro. Es una ayuda de matching de presentación, no prueba de identidad. `team_for()` y la ruta que lo llama deben tratar el resultado como candidato, no como crosswalk certificado.
7. El auditor de evidencia F3a.3 requiere dos partidos distintos y una referencia por aparición, pero el pipeline actual no construye ni persiste ese paquete de evidencia antes de escribir `Team.api_id`.

## Política nueva (sin integración runtime)

`audit_api_football_team_link()` clasifica el estado sin asignar ni modificar IDs:

| Estado | Significado | Acción permitida |
|---|---|---|
| `candidate_only` | `Team.api_id` vacío y el ID entrante válido | No asignar todavía; exigir evidencia independiente multi-partido |
| `already_equal_unproven` | Los valores coinciden | No certificar procedencia; el valor legacy pudo originarse en matching nominal |
| `conflict` | ID existente distinto del entrante | Cuarentena y revisión; nunca sobrescribir automáticamente |
| `rejected` | Deporte o IDs inválidos | Rechazar la decisión |

El helper solo acepta `canonical_sport="SOC"`, IDs enteros positivos (bool excluido) y no tiene acceso a nombres, DB o proveedor. No contiene un campo de asignación ni persiste datos.

## Matriz de riesgo y tratamiento

| Situación | Riesgo | Tratamiento requerido antes de F3b |
|---|---|---|
| Team.api_id vacío | Matching nominal pudo seleccionar Team equivocado | Auditoría multi-partido con IDs de fixture y orientación |
| Team.api_id igual al entrante | Igualdad no demuestra cómo se creó el vínculo | Marcar procedencia desconocida hasta reconstruir evidencia |
| Team.api_id distinto | Dos identidades externas compiten por el mismo Team | Cuarentena; no overwrite ni majority vote |
| Dos Teams con mismo API ID | Índice único impide persistencia simultánea, pero el conflicto de selección debe ser visible | Reporte explícito de colisión por deporte/namespace |
| Renombrado/alias | Puede afectar matching textual | Alias solo como metadata; identidad por ID externo verificado |
| Match resuelto por nombres/kickoff | Puede enlazar fixture a partido equivocado | Exigir equipos canónicos verificados y evidencia del evento |

## Pruebas

Ocho pruebas offline escritas para: candidato sin asignación, igualdad sin procedencia, conflicto, deporte incorrecto, IDs entrantes inválidos, IDs existentes inválidos, conflicto simétrico y ausencia de payload de asignación.

Estas pruebas ejercitan únicamente el helper puro. La suite no se ha declarado ejecutada hasta completar Actions para el SHA correspondiente.

## Decisión de arquitectura

- No migrar todavía `Team.api_id` ni poblar crosswalk persistente.
- Mantener `Team.api_id` como compatibilidad legacy mientras se prepara un registro namespaced independiente.
- Antes de F3b, construir un reporte offline que lea las filas locales existentes (cuando exista acceso autorizado a una copia de DB) y clasifique missing/equal/conflict/duplicate por `sport + provider + external_id`, sin exportar datos sensibles.
- La futura resolución debe exigir dos o más partidos con IDs de fixture y equipos canónicos ya verificados; un nombre aproximado nunca puede promoverse a identidad.
- Resolver el ID de equipo no demuestra que dos IDs de evento representen el mismo partido; el crosswalk de eventos F sigue siendo una decisión separada.

## Límites y guardrails

No se ejecutaron queries contra DB, no se leyeron filas de producción, no se consultó API-Football, no se descargaron fixtures, no hubo backfill ni consumo de créditos. No se cambió `pipeline.py`, `names.py`, `Team`, esquema, migraciones, Prediction ni Top5. No se modificó `main`, no hubo merge/deploy ni trabajo Cloudflare.
