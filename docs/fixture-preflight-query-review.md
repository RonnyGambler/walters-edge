# WolfEdge — revisión de seguridad y precisión del preflight de fixtures

**Fecha:** 30 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** revisión estática de consultas candidatas. Ninguna consulta fue ejecutada contra una base de datos.

## 1. Propósito

Revisar `docs/fixture-migration-preflight-plan.md` contra los modelos ORM y los flujos de código actuales para detectar falsos negativos, falsos positivos, joins insuficientemente namespaced y consultas que podrían resultar costosas.

Esta revisión no autoriza acceso a una base de datos compartida, ejecución de SQL, exportación de datos, DDL, migraciones ni backfills.

## 2. Dictamen

El plan es una buena base y mantiene correctamente la separación entre perfilado read-only y cualquier reparación. Antes de ejecutarlo, debe ajustarse en los puntos siguientes:

1. Las consultas de TeamStat no deben unir únicamente por el entero `fixture_id`; deben aplicar la procedencia `source` y la identidad SOC heredada verificable.
2. Las comparaciones de `FixtureStatsSync` deben usar `IS DISTINCT FROM` para detectar discrepancias con valores NULL.
3. Las consultas agrupadas por identidad única deben interpretarse como comprobaciones de integridad de constraint, no como un detector general de identidad multi-provider.
4. La auditoría NBA debe comprobar reciprocidad de la pareja de equipos, no solo contar dos IDs distintos.
5. Las referencias históricas de settlement deben inventariarse por separado de las predicciones no liquidadas; el resultado shadow actual congela el marcador, pero no una referencia/versionado completo de la evidencia de resultado.

## 3. Ajustes de consultas

### 3.1 TeamStat: no unir por fixture_id numérico aislado

El modelo `TeamStat` tiene unicidad `(team_id, fixture_id)` y un campo `source`; no tiene proveedor ni FK a Match. `Match.fixture_id` es un entero comentado como ID API-Football. Por tanto, un join solo por ese entero y equipo puede encontrar un Match de otro namespace.

Consulta candidata más estricta para las filas cuyo origen declara API-Football:

```sql
SELECT ts.id, ts.team_id, ts.fixture_id, ts.source,
       COUNT(DISTINCT m.id) AS candidate_matches,
       ARRAY_AGG(DISTINCT m.id ORDER BY m.id) AS match_ids
FROM team_stats ts
LEFT JOIN matches m
  ON m.sport = 'SOC'
 AND m.ext_id = ('af-' || CAST(ts.fixture_id AS VARCHAR))
 AND m.fixture_id = ts.fixture_id
 AND (m.home_id = ts.team_id OR m.away_id = ts.team_id)
WHERE ts.source = 'api_football'
GROUP BY ts.id, ts.team_id, ts.fixture_id, ts.source
HAVING COUNT(DISTINCT m.id) <> 1
ORDER BY ts.id
LIMIT 1000;
```

Interpretación: 0 candidatos = huérfano/no resuelto; más de 1 = conflicto. El resultado no autoriza crear Match ni reparar filas. Las filas con otro `source` deben clasificarse como namespace desconocido hasta que exista contrato explícito; no deben forzarse dentro de API-Football.

### 3.2 FixtureStatsSync: comparación NULL-safe

El modelo exige `provider`, `fixture_id`, `match_id`, `league`; el unique actual es `(provider, fixture_id)`. La comparación anterior `fs.fixture_id <> m.fixture_id` no detecta un `m.fixture_id IS NULL` por la semántica SQL de NULL.

```sql
SELECT fs.id, fs.provider, fs.fixture_id, fs.match_id,
       fs.league, m.sport, m.league AS match_league,
       m.ext_id, m.fixture_id AS match_fixture_id
FROM fixture_stats_sync fs
LEFT JOIN matches m ON m.id = fs.match_id
WHERE m.id IS NULL
   OR fs.fixture_id IS DISTINCT FROM m.fixture_id
   OR fs.league IS DISTINCT FROM m.league
   OR (fs.provider = 'api_football' AND (
          m.sport IS DISTINCT FROM 'SOC'
          OR m.ext_id IS DISTINCT FROM ('af-' || CAST(fs.fixture_id AS VARCHAR))
      ))
ORDER BY fs.id
LIMIT 1000;
```

La regla API-Football se aplica solo cuando el provider es exactamente `api_football`; otros providers deben quedar para un contrato separado, no ser reinterpretados por esta consulta.

### 3.3 Constraint de Match

Las consultas agrupadas por `(league, ext_id)` son útiles como verificación de que la constraint real existe y está activa. Si la constraint se aplica correctamente, las consultas de duplicados exactos deberían devolver cero filas. No demuestran que el namespace sea globalmente correcto: dos proveedores pueden colisionar antes de llegar a Match o ser unidos por la lógica de upsert.

La consulta agrupada por `(sport, league, ext_id)` no añade una dimensión útil para detectar duplicados cuando la constraint `(league, ext_id)` ya existe; conservarla solo si el objetivo explícito es comparar la constraint declarada con los índices efectivos de la DB.

### 3.4 IDs numéricos repetidos

La agrupación por `Match.fixture_id` debe etiquetarse como **candidatos de colisión**, nunca como duplicados confirmados. El campo es nullable y se comenta como API-Football, pero no contiene provider. Antes de interpretarlo, el informe debe separar:
- filas SOC con `ext_id = af-{fixture_id}`;
- filas SOC legacy con ID numérico sin prefijo;
- filas de otros deportes;
- filas con `fixture_id` y `ext_id` discordantes;
- filas sin namespace demostrable.

No convertir el entero a una identidad universal ni combinar filas por ese valor.

### 3.5 NBA: comprobar reciprocidad

Contar dos IDs de equipo distintos por `provider/game/observed_at` no prueba que las dos observaciones se apunten mutuamente. Una pareja puede estar duplicada o no ser recíproca. Consulta candidata:

```sql
SELECT a.provider, a.provider_game_id, a.observed_at,
       a.provider_team_id AS team_a,
       a.opponent_provider_team_id AS a_says_opponent,
       b.provider_team_id AS team_b,
       b.opponent_provider_team_id AS b_says_opponent
FROM nba_team_game_observations a
LEFT JOIN nba_team_game_observations b
  ON b.provider = a.provider
 AND b.provider_game_id = a.provider_game_id
 AND b.observed_at = a.observed_at
 AND b.provider_team_id = a.opponent_provider_team_id
WHERE b.id IS NULL
   OR b.opponent_provider_team_id IS DISTINCT FROM a.provider_team_id
ORDER BY a.observed_at DESC
LIMIT 1000;
```

Además, agrupar por `provider, provider_game_id, observed_at` para detectar conteos distintos de dos filas, pero no asumir que el conteo por sí solo verifica el par.

### 3.6 Predicciones y settlement

Las consultas de referencias FK son apropiadas para verificar integridad local, pero no prueban que un Match sea el evento externo correcto. Para shadow settlement, añadir una extracción limitada de filas liquidadas con `result`, `settled_at`, `match_id`, `feature_cutoff` y `engine_version`, sin exportar snapshots JSON completos. Comparar estado de Match y fecha de settlement sirve para detectar anomalías, pero una discrepancia no se corrige automáticamente.

El settlement actual escribe outcome y marcador en `ShadowPrediction.result` con `settled_at`; no guarda en esa estructura una referencia de fuente/corrección ni una versión de evidencia de resultado. El resultado queda congelado en la fila, pero su procedencia es insuficiente para un historial completo de re-settlement. Cualquier mejora debe ser un evento correctivo separado, nunca un overwrite silencioso de resultados históricos.

### 3.7 Cuotas

`OddsSnap` es una única fila por `match_id/market`, actualizada por observaciones posteriores. El preflight solo puede verificar integridad de FK y consistencia temporal básica; no puede inferir una serie histórica de precios ni CLV. No construir backtests de mercado a partir de este snapshot como si fuera un event store.

## 4. Riesgos de coste de consulta

Antes de cualquier ejecución autorizada:

- comprobar índices efectivos de las columnas de join y filtros;
- revisar `EXPLAIN` en un schema sintético y con volumen representativo;
- mantener límites y agregaciones acotadas;
- evitar `ARRAY_AGG` de grupos potencialmente masivos; preferir conteos y muestras limitadas por anomalía;
- no ejecutar un join global de TeamStat × Match sin filtros de fuente/deporte/namespace;
- registrar query version y duración;
- detenerse ante sequential scans inesperados o locks.

## 5. Pruebas sintéticas que deben preceder al preflight real

Crear un schema de prueba que represente las migraciones 0017–0020 y probar:

1. TeamStat API-Football unido a Match SOC correcto.
2. Mismo numeric fixture ID en Match de otro deporte: no debe convertirse en candidato.
3. TeamStat de source desconocido: debe quedar unresolved.
4. FixtureStatsSync cuyo Match tiene fixture_id NULL: el query debe detectarlo.
5. FixtureStatsSync con provider distinto de API-Football: no aplicar prefijo `af-`.
6. NBA con dos observaciones recíprocas: válido.
7. NBA con dos observaciones no recíprocas: anomalía.
8. NBA con una o tres observaciones por snapshot: anomalía.
9. Shadow settled con marcador copiado y posterior corrección de Match: preservar el resultado histórico y marcar discrepancia, no mutar.
10. Match duplicado imposible bajo constraint activa: la prueba debe demostrar la constraint; si se desactiva en fixture de test, el preflight debe detectarlo.

## 6. Estado y gates

- [x] Revisión estática de los queries contra los campos ORM visibles.
- [x] Identificación de comparaciones no NULL-safe y joins sin namespace suficiente.
- [x] Distinción entre OddsSnap actual y un histórico de cuotas.
- [x] Identificación del límite de provenance en shadow settlement.
- [ ] Validar todas las consultas sobre schema sintético y migraciones reproducibles.
- [ ] Revisar índices y planes de ejecución sintéticos.
- [ ] Aprobación expresa de entorno/rol read-only antes de cualquier consulta a datos reales.
- [ ] Revisar resultados con responsable de dominio; no auto-reparar.
- [ ] Diseñar evento de corrección de settlement y evidencia de resultado antes de re-settlement operativo.

**Conclusión:** el plan de preflight no debe ejecutarse literalmente todavía. Se puede mejorar y probar con datos sintéticos sin tocar bases reales. No se ha ejecutado SQL, no se ha accedido a DB, no se han cambiado modelos/migraciones ni se han llamado proveedores.

## 7. Pruebas sintéticas implementadas

Se añadió `backend/tests/test_fixture_preflight_queries.py` con un schema SQLite en memoria y cuatro regresiones SQL:

1. TeamStat solo se asocia a Match SOC cuando la fuente es API-Football y coinciden `af-{fixture_id}`, sport, fixture y equipo; una coincidencia numérica NBA no se acepta.
2. FixtureStatsSync detecta diferencias NULL-safe en fixture_id/league y aplica la regla `af-` solo al provider exacto `api_football`.
3. NBA exige pareja recíproca por provider/game/observed_at, no solo dos filas.
4. NBA detecta snapshots con una o tres observaciones (la cardinalidad debe ser exactamente dos).
5. NBA detecta observaciones duplicadas del mismo equipo aunque el total del snapshot sea dos.
6. Una corrección posterior del marcador en Match se identifica sin reescribir el resultado congelado en ShadowPrediction.

Estas pruebas son sintéticas y no consultan bases de datos configuradas ni ejecutan migraciones reales. SQLite valida la semántica funcional básica; aún falta ejecutar CI y, más adelante, revisar los planes/índices en PostgreSQL sintético. No equivalen a validación de performance ni a un preflight de datos reales.

**Estado de CI:** el commit de tests `383eae1d5079abca9dc8418bc9b8ccc9723ef6d9` todavía no tiene workflow run visible en la consulta de GitHub Actions realizada durante esta revisión. No se declara que las pruebas hayan pasado.

## 8. CI follow-up — syntax failure found and corrected

Workflow #1153 (`52820782149`) ran on test commit `383eae1d5079abca9dc8418bc9b8ccc9723ef6d9` and failed during pytest collection. The failure was a Python string-escaping SyntaxError in the settlement test's inline JSON SQL literal; migrations, dependency installation and ledger validation had already succeeded, but the test suite did not run.

The test was corrected in commit `932d4a6b6f619085b29ad25c0388c1caa48b024e` by replacing the fragile inline JSON SQL literal with a bound SQLAlchemy parameter. This is a test-only correction; no production/runtime code or schema changed.

GitHub Actions lookup for the corrected HEAD returned no run at the time of this note. Therefore the correction is **not yet CI-verified**, and the six tests are not claimed as passing. The next gate is a successful backend P0 workflow on the corrected code-bearing commit.

## 8. Resultado de CI y corrección de expectativa

La ejecución #1155 (`62367931d9fc7896e2ca06509575e9ab29ae351b`) completó las migraciones y la validación del ledger, y ejecutó 793 pruebas: 792 pasaron y una falló. El único fallo fue la expectativa de `test_fixture_stats_preflight_detects_null_safe_fixture_and_league_mismatch`: la consulta devolvió `[1]`, mientras el test esperaba `[1, 3]`.

La fila 3 era un registro `other_provider` correctamente asociado a un Match NBA con el mismo fixture y league. La consulta aplica la convención `af-` exclusivamente a `api_football`; por tanto, no había discrepancia demostrada en esa fila. El test, no la consulta, contenía el falso positivo.

Se corrigió la expectativa a `[1]` en el commit `0cafea6d23e874efc5ee9ec970c281702a60fcd6`. Esto no cambia runtime ni relaja una validación válida: alinea el test con la regla de namespace documentada. La nueva ejecución CI de este commit queda pendiente de observación.
