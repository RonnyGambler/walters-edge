# F3a.10.5 — soporte shadow para historical_backfill sin Team canónico previo (2027-01-01)

## Objetivo

Permitir que el observer puro clasifique el boundary `historical_backfill._team` cuando el helper está a punto de crear un Team nuevo y, por tanto, todavía no existe un `canonical_team_id`. No se inventa un ID sintético ni se confunde el ID externo API-Football con la identidad interna.

## Cambios

- `team_link_policy.classify_provider_team_link` ahora admite `canonical_team_id=None` únicamente como identidad interna todavía no materializada. Un ID interno presente sigue sujeto a validación positiva.
- La política rechaza la combinación `canonical_team_id=None` + `evidence_verified=True`: no se puede certificar ni resolver una asociación sin un Team canónico.
- `adapt_api_football_soccer_team_link` acepta ese estado ausente y lo pasa a la política sin conversión ni sustitución.
- `observe_api_football_soccer_team_link` acepta `canonical_team_id: int | None`; la observación conserva el valor null en decisión y evento.
- El envelope añade el boundary exacto `historical_backfill._team` a la allowlist.
- Se añadieron tres tests para el caso sin Team canónico: candidato nuevo, ID legacy existente y conflicto. El test de boundaries revisa explícitamente los tres callsites revisados.

## Semántica esperada para backfill

| Estado local | ID entrante | Decisión shadow | ID canónico en evento |
|---|---:|---|---|
| Team aún no existe | válido | candidate_only | null |
| Team por nombre con ID legacy igual | igual | legacy_unknown | null |
| Team por nombre con ID legacy distinto | distinto | conflict | null |

La observación es descriptiva, no autoritativa. No permite resolver el crosswalk, no habilita `Team.api_id`, no altera el comportamiento actual de `_team` y no certifica la asociación por coincidencia de nombre.

## Validación y estado

- Tests de observer: 14 definidos (11 anteriores + 3 nuevos).
- Los cinco archivos modificados se leyeron de vuelta desde GitHub y se verificó que el commit final contiene los cambios.
- SHA final: `820409aa6fc1016fc9ad1b847eac4d7c500c3ae7`.
- Workflow #1263 (run ID `53097019209`) se inició para el SHA de código `820409aa6fc1016fc9ad1b847eac4d7c500c3ae7`. Workflow #1263 (run `53097019209`) terminó con **success** para el SHA de código `820409aa6fc1016fc9ad1b847eac4d7c500c3ae7`. El job `tests` completó correctamente checkout, dependencias, migraciones, validación del ledger y backend/ledger tests incluyendo concurrencia PostgreSQL. F3a.10.5 queda **CI aprobado**. El warning deprecación Node.js 20 de actions/checkout@v4 y actions/setup-python@v5 es advertencia de plataforma, no fallo de tests.
- El workflow #1258 del SHA anterior valida el baseline F3a.10.2, no estos cambios F3a.10.5.

## Límites

No se conectó el observer al runtime de `historical_backfill._team`; no se añadió persistencia ni se descartaron eventos en silencio. No se modificó el comportamiento del backfill, ningún modelo ORM, schema o migración. No hubo llamadas a APIs deportivas, backfill, créditos, cambios NBA, merge, deploy ni Cloudflare.
