# Gate F3a.4 — fixtures offline de identidad Soccer/NBA

Fecha: 2026-12-31

## Alcance

Se añadió un paquete de fixtures **sintéticos** para ejercitar los contratos ya implementados en F3a.2 y F3a.3. No se consultaron proveedores, no se descargaron datos y no se crearon mappings reales.

Archivos:
- `backend/tests/fixtures/provider_team_identity_f3a4.json`
- `backend/tests/test_provider_team_identity_f3a4.py`

## Cobertura sintética

| Deporte | Namespace | IDs externos ficticios | IDs Team canónicos ficticios | Partidos por identidad |
|---|---|---:|---:|---:|
| Soccer | api_football | 2 | 2 | 2 |
| NBA | api_sports | 2 | 2 | 2 |
| Total | — | 4 | 4 | 8 apariciones de equipo-partido |

Los aliases de presentación están incluidos como metadata no autoritativa. El resolver no los recibe ni los utiliza. Los roles home/away cambian entre partidos para probar que la sede no define identidad.

También se incluye un ejemplo NBA de The Odds API con event ID y nombres, pero sin provider team IDs. El ejemplo debe permanecer no resoluble: un ID de evento y nombres de presentación no constituyen identidad de equipo.

## Pruebas añadidas

Siete pruebas offline:
1. el fixture declara explícitamente que es sintético;
2. las cuatro identidades de prueba satisfacen el auditor con dos partidos distintos;
3. solo un resultado verificado del auditor se convierte en mapping del resolver;
4. cambios de aliases no alteran la resolución;
5. el mismo ID externo en otro namespace de proveedor no resuelve;
6. event ID + nombres sin IDs de equipo permanece no resoluble;
7. un target canónico contradictorio produce estado ambiguous, sin voto mayoritario.

Estas pruebas validan el comportamiento del contrato, no la verdad de los mappings inventados. Los IDs `201/202/301/302` no se corresponden con registros reales de la base de datos.

## Evidencia real disponible — separada de los fixtures

- Soccer: el adaptador API-Football expone fixture ID e IDs de equipo; el código existente asigna IDs a `Team.api_id`, cuyo namespace está documentado como API-Football. El inventario previo advierte que la asociación inicial a Team puede derivarse de nombres y que los conflictos no están auditados. No hay un set offline revisado de varios partidos enlazados a `Team.id` que certifique el crosswalk.
- NBA: API-Sports ahora preserva IDs externos de equipo en su DTO, pero el fixture offline existente solo prueba un partido sintético. No se demuestra equivalencia con IDs de The Odds API ni con `Team.id`. The Odds API no aporta provider team IDs en el DTO de cuotas inspeccionado.

## Resultado de Gate F3a.4

- Contrato y pruebas sintéticas: implementados.
- Cobertura de test: 4 identidades ficticias, 8 apariciones equipo-partido, 7 pruebas nuevas.
- Mappings reales Soccer: 0 certificados.
- Mappings reales NBA: 0 certificados.
- Crosswalk persistible: bloqueado.
- Integración en `pipeline.ingest_results()`: bloqueada.
- Gate F3b ORM/migración: no iniciar hasta tener evidencia real revisable y resolver la procedencia de IDs.

## Guardrails

No runtime, schema, ORM, migraciones, DB writes, provider calls, backfills, créditos, Prediction/Top5, main, merge, deploy ni Cloudflare. Los fixtures solo existen dentro de la suite offline y están marcados como sintéticos.
