# Gate F3a.3 — auditoría de evidencia de identidad de equipos

Fecha: 2026-12-31

## Resultado del inventario disponible en staging

Se inspeccionaron los adaptadores y fixtures offline disponibles:

- API-Sports `finished_games()` conserva `provider=api_sports`, IDs de partido y los IDs externos de home/away como strings. La prueba `test_api_sports_team_identity.py` contiene un único partido NBA sintético para probar preservación de IDs; no es evidencia de una correspondencia real con `Team.id`.
- API-Football `_fixture()` conserva `fixture_id`, `home_api_id` y `away_api_id`. El pipeline asigna actualmente esos IDs a `Team.api_id`, que está documentado como identidad API-Football.
- El repositorio inspeccionado no aporta un conjunto offline de múltiples partidos, revisado y enlazado a IDs canónicos `Team.id`, que permita certificar mappings reales para Soccer o NBA.
- No se consultaron proveedores ni se extrajeron datos nuevos. No se generan mappings reales en este gate.

Conclusión: la preservación de IDs externos está implementada, pero la cobertura de evidencia real para crosswalks permanece pendiente. No se debe poblar una tabla de mappings con IDs inferidos por nombre.

## Auditor de evidencia añadido

`backend/app/providers/odds/team_identity_evidence.py` evalúa registros explícitos por partido para una única identidad namespaced. Requiere por defecto al menos dos partidos distintos, un único target canónico, deporte coherente y referencias de evidencia no vacías.

- `verified`: misma correspondencia explícita en al menos dos partidos distintos.
- `insufficient`: falta evidencia o no alcanza el mínimo.
- `ambiguous`: los partidos apuntan a distintos equipos canónicos o deportes.
- `rejected`: datos malformados, namespaces mezclados o aparición duplicada del equipo en un partido.

No usa mayoría para resolver contradicciones. Un equipo puede aparecer como local en un partido y visitante en otro. Los nombres no son parte de la identidad.

## Pruebas

Añadidas 11 pruebas offline en `backend/tests/test_provider_team_identity_evidence.py`: mínimo de partidos, conflicto de targets, deporte, namespace, duplicados, referencias, roles y evidencia vacía. Están escritas; CI aún pendiente.

## Límites y siguiente gate

Este auditor verifica evidencia ya suministrada; no crea por sí mismo correspondencias verdaderas. Para certificar mappings hacen falta fixtures offline de varios partidos que contengan IDs de proveedor y referencias verificables a equipos canónicos.

Siguiente paso después de obtener esos fixtures: revisar mappings Soccer/NBA, producir un reporte de cobertura/ambigüedad y solo entonces diseñar Gate F3b (ORM + migración append-only). No conectar aún `ingest_results()`.

Sin proveedor calls, backfills, créditos, DB writes, cambios de `main`, merge, deploy ni cambios de Cloudflare.
