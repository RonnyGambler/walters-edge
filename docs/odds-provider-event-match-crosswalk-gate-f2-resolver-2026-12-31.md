# Gate F2 — resolver offline de evento proveedor a Match canónico (31 dic 2026)

Estado: implementación pura y suite offline escritas; CI aún no disponible/verificada para el SHA de esta entrega. Sin integración DB, migración ni conexión a ingestión.

## Implementación

Archivo: `backend/app/providers/odds/event_match_resolution.py`

API pura:
- `EventEvidence`: proveedor + event ID + sport + league + kickoff aware + IDs canónicos de home/away + neutral.
- `CanonicalMatchEvidence`: ID local Match + sport/league + kickoff aware + IDs canónicos ordenados home/away + neutral; opcionalmente proveedor/event ID exactos sólo cuando ya estén independientemente verificados.
- `Resolution`: status `resolved | rejected | ambiguous`, método, match_id y razón estable.
- `resolve_provider_event(..., kickoff_tolerance=...)`: sin DB, I/O, nombres fuzzy, side effects ni llamadas a proveedores.

## Reglas aplicadas

1. Fail-closed ante proveedor/event ID, sport/league, kickoff, IDs de equipo o tolerancia inválidos.
2. Rechaza kickoff naive; compara instantes UTC, con tolerancia explícita suministrada por el llamador.
3. Un ID exacto sólo resuelve cuando el candidato declara el mismo namespace provider/event ID y sus metadatos de deporte, liga, equipos ordenados, neutralidad y kickoff también coinciden.
4. Cross-provider sólo puede resolverse con IDs de equipo ya mapeados al mismo Team canónico, mismo orden home/away, sport/league, neutralidad y kickoff dentro de tolerancia.
5. No usa nombres, similitud textual, kickoff por sí solo ni inversión home/away.
6. Más de un candidato compatible o más de un mapping exacto se marca ambiguous.
7. Un ID exacto con metadatos contradictorios se rechaza; no cae silenciosamente a heurística alternativa.
8. El módulo no persiste nada ni crea por sí mismo mappings de proveedor a equipo. Esa evidencia debe venir de una fuente verificada externa al resolver.

## Pruebas escritas

Archivo: `backend/tests/test_provider_event_match_resolution.py`

15 tests offline:
- resolución cross-provider con IDs canónicos verificados;
- resolución por ID exacto registrado;
- identidad provider/event incompleta;
- kickoff naive;
- coincidencia sólo por kickoff;
- home/away invertidos;
- sport/league conflictivos;
- neutralidad distinta;
- tolerancia inclusiva y normalización de timezone;
- kickoff fuera de tolerancia;
- candidatos ambiguos;
- mapping exacto duplicado;
- metadatos contradictorios para ID exacto;
- tolerancia negativa;
- IDs de equipo inválidos.

## Limitaciones / bloqueos explícitos

- No se implementó aún la fuente/registro de identidades provider-team → Team canónico. Sin esos IDs verificados, el resolver no puede cruzar The Odds API con API-Football/API-Sports.
- La tolerancia de kickoff no se fija globalmente: debe decidirse por deporte/competición con evidencia y casos de reprogramación. La función obliga a que el caller la proporcione.
- La neutralidad debe estar disponible y verificada; no se infiere por venue/name.
- El resolver puro no garantiza idempotencia DB ni concurrencia; eso corresponde a Gate F3/F4 con constraints y transacciones.
- No se añadieron fixtures de proveedor ni se consultaron APIs.

## Validación y seguridad

Los dos archivos se recuperaron desde la rama `staging/p0-security` tras su creación. Para el commit de tests `6334386fcc27c05bf8fab5749c31b810697dffe2`, GitHub no devolvió workflow runs de push ni pull_request y tampoco status checks. Por tanto:
- 15 pruebas escritas;
- 0 pruebas declaradas ejecutadas en CI para este SHA;
- CI pendiente, no verde;
- no se declara validación local.

No hubo cambios en `main`, merge, deploy, migración, DB compartida, provider calls, backfills ni consumo de créditos.
