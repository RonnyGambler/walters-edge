# WolfEdge — plan de preflight read-only para identidad de fixtures

**Fecha:** 30 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** plan y consultas candidatas; no ejecutadas.

## 1. Propósito y restricciones

Este documento prepara el inventario necesario antes de cambiar la identidad de fixtures. Su finalidad es descubrir colisiones, duplicados, filas huérfanas lógicas y referencias incompatibles sin modificar datos.

**No es autorización para ejecutar SQL en producción o staging compartido.** Cualquier inspección de filas reales requiere aprobación y un entorno/rol read-only. No se incluyen UPDATE, DELETE, INSERT, DDL ni backfills. Las consultas deben adaptarse y revisarse contra el schema real antes de ejecutarse.

## 2. Reglas de ejecución

- Usar transacción read-only, aislamiento consistente y timeout corto.
- No consultar payloads sensibles ni exportar datos personales.
- Limitar resultados y resumir conteos; no extraer tablas completas.
- Registrar DB/entorno, schema revision, instante UTC, query version, operador y hash del informe.
- No inferir que una colisión numérica representa el mismo evento.
- Cualquier error, discrepancia de schema o resultado inesperado detiene el preflight; no se corrige en la misma sesión.
- Ejecutar primero sobre una copia sintética y validar que las consultas no hacen scans desproporcionados.

## 3. Perfil de Match

### 3.1 Duplicados por identidad SOC heredada

```sql
SELECT league, ext_id, COUNT(*) AS rows,
       ARRAY_AGG(id ORDER BY id) AS match_ids
FROM matches
WHERE sport = 'SOC'
GROUP BY league, ext_id
HAVING COUNT(*) > 1
ORDER BY rows DESC, league, ext_id
LIMIT 500;
```

La constraint actual `(league, ext_id)` debería impedir duplicados exactos si está activa. La consulta verifica datos/constraints reales, no asume que la migración histórica se aplicó correctamente.

### 3.2 IDs numéricos repetidos entre ligas/deportes

```sql
SELECT fixture_id,
       COUNT(*) AS match_rows,
       COUNT(DISTINCT sport) AS sports,
       COUNT(DISTINCT league) AS leagues,
       ARRAY_AGG(id ORDER BY id) AS match_ids
FROM matches
WHERE fixture_id IS NOT NULL
GROUP BY fixture_id
HAVING COUNT(*) > 1
ORDER BY match_rows DESC, fixture_id
LIMIT 1000;
```

Es una señal de revisión, no prueba de colisión: puede haber IDs del mismo proveedor repetidos en más de una fila por duplicado local, o IDs coincidentes en namespaces distintos.

### 3.3 Coherencia SOC entre ext_id y fixture_id

```sql
SELECT id, league, ext_id, fixture_id
FROM matches
WHERE sport = 'SOC'
  AND fixture_id IS NOT NULL
  AND ext_id <> ('af-' || CAST(fixture_id AS VARCHAR))
ORDER BY id
LIMIT 1000;
```

Clasificar filas heredadas, incompletas y conflictos; no normalizar automáticamente.

### 3.4 Colisiones por external key y provider candidates

```sql
SELECT sport, league, ext_id, COUNT(*) AS rows,
       ARRAY_AGG(id ORDER BY id) AS match_ids
FROM matches
GROUP BY sport, league, ext_id
HAVING COUNT(*) > 1
ORDER BY rows DESC
LIMIT 1000;
```

Esta consulta es redundante si `(league, ext_id)` está efectivamente garantizada; se conserva como comprobación de integridad.

## 4. Perfil de TeamStat y FixtureStatsSync

### 4.1 TeamStat sin partido local coincidente

```sql
SELECT ts.id, ts.team_id, ts.fixture_id, ts.source
FROM team_stats ts
LEFT JOIN matches m
  ON m.fixture_id = ts.fixture_id
 AND (m.home_id = ts.team_id OR m.away_id = ts.team_id)
WHERE m.id IS NULL
ORDER BY ts.id
LIMIT 1000;
```

Revisar registros huérfanos o IDs cuyo namespace no puede inferirse. No crear Match a partir de TeamStat.

### 4.2 TeamStat asociado a más de un Match

```sql
SELECT ts.team_id, ts.fixture_id,
       COUNT(DISTINCT m.id) AS candidate_matches,
       ARRAY_AGG(DISTINCT m.id ORDER BY m.id) AS match_ids
FROM team_stats ts
JOIN matches m
  ON m.fixture_id = ts.fixture_id
 AND (m.home_id = ts.team_id OR m.away_id = ts.team_id)
GROUP BY ts.team_id, ts.fixture_id
HAVING COUNT(DISTINCT m.id) <> 1
ORDER BY candidate_matches DESC
LIMIT 1000;
```

La clave actual de TeamStat no basta para decidir qué Match corresponde si aparecen varios candidatos.

### 4.3 FixtureStatsSync y Match discordantes

```sql
SELECT fs.id, fs.provider, fs.fixture_id, fs.match_id,
       fs.league, m.sport, m.league AS match_league, m.ext_id, m.fixture_id AS match_fixture_id
FROM fixture_stats_sync fs
LEFT JOIN matches m ON m.id = fs.match_id
WHERE m.id IS NULL
   OR fs.fixture_id <> m.fixture_id
   OR fs.league <> m.league
ORDER BY fs.id
LIMIT 1000;
```

La FK debería impedir un Match inexistente; el resto de discrepancias deben quedar visibles.

## 5. Perfil de predicciones, shadow y cuotas

### 5.1 Referencias y atributos básicos

```sql
SELECT sp.id AS shadow_id, sp.match_id, sp.sport AS shadow_sport,
       m.sport AS match_sport, m.league, m.ext_id, m.fixture_id
FROM shadow_predictions sp
LEFT JOIN matches m ON m.id = sp.match_id
WHERE m.id IS NULL OR sp.sport <> m.sport
ORDER BY sp.id
LIMIT 1000;
```

```sql
SELECT mp.id AS prediction_id, mp.match_id, mp.sport AS prediction_sport,
       m.sport AS match_sport, m.league, m.ext_id
FROM model_predictions mp
LEFT JOIN matches m ON m.id = mp.match_id
WHERE m.id IS NULL OR (mp.sport IS NOT NULL AND mp.sport <> m.sport)
ORDER BY mp.id
LIMIT 1000;
```

No cambiar match_id ni fusionar predicciones por similitud. Las referencias históricas son evidencia.

### 5.2 Snapshots de cuotas

```sql
SELECT o.match_id, o.market, o.fetched_at, m.sport, m.league, m.ext_id
FROM odds o
LEFT JOIN matches m ON m.id = o.match_id
WHERE m.id IS NULL
ORDER BY o.fetched_at DESC
LIMIT 1000;
```

El inventario de OddsSnap solo describe el último snapshot disponible. No permite reconstruir toda la trayectoria de precios.

### 5.3 Correcciones históricas

```sql
SELECT hc.id, hc.match_id, hc.provider, hc.provider_fixture_id,
       hc.field_name, hc.observed_at, m.sport, m.league, m.ext_id
FROM historical_corrections hc
LEFT JOIN matches m ON m.id = hc.match_id
WHERE m.id IS NULL
ORDER BY hc.observed_at DESC
LIMIT 1000;
```

Comparar `provider_fixture_id` con el crosswalk propuesto solo después de definir el namespace oficial; el texto por sí solo no demuestra identidad.

## 6. Perfil NBA observations

```sql
SELECT provider, provider_game_id, observed_at,
       COUNT(DISTINCT provider_team_id) AS team_count,
       ARRAY_AGG(DISTINCT provider_team_id ORDER BY provider_team_id) AS provider_team_ids
FROM nba_team_game_observations
GROUP BY provider, provider_game_id, observed_at
HAVING COUNT(DISTINCT provider_team_id) <> 2
ORDER BY observed_at DESC
LIMIT 1000;
```

Detecta snapshots que no contienen exactamente dos equipos; no prueba que las filas sean recíprocas. La validación de reciprocidad debe contrastar `provider_team_id` y `opponent_provider_team_id` para cada pareja.

## 7. Resultados del informe

El informe debe contener como mínimo:

- filas totales por tabla relevante;
- conteos y muestras limitadas de cada anomalía;
- constraint/index real observado, nombre, columnas y estado;
- conteos por sport/provider/league sin exponer payloads;
- referencias de Match usadas por predicciones y shadow;
- cobertura de external IDs y proporción de fixtures unresolved;
- discrepancias entre provider ID, numeric fixture_id y Match local;
- clasificación: confirmed duplicate, namespace collision candidate, orphan, ambiguous, legacy/unknown;
- decisión: stop, investigate, safe for synthetic migration test; nunca auto-repair.

No publicar un «porcentaje de cobertura» sin denominador y reglas explícitas.

## 8. Secuencia de gates

1. Validar las consultas contra un schema sintético que reproduzca migrations 0017–0020.
2. Revisar plan de ejecución e índices; no ejecutar queries amplias sobre DB compartida sin límites.
3. Obtener autorización expresa para el entorno read-only y definir retención del informe.
4. Ejecutar y revisar anomalías con el domain owner.
5. Solo con namespace y política aprobados, preparar migración aditiva sintética.
6. Una eventual lectura/backfill real requiere una autorización independiente y plan de rollback.

**Estado:** plan documental. Ninguna consulta de este archivo ha sido ejecutada. No hubo conexión a base de datos, cambio de schema, backfill, llamada de proveedor ni gasto.
## 9. Revisión de seguridad y precisión

Antes de ejecutar cualquier consulta, aplicar las correcciones y limitaciones documentadas en `docs/fixture-preflight-query-review.md`. En particular, no unir TeamStat por numeric fixture_id aislado, usar comparaciones NULL-safe en FixtureStatsSync, verificar reciprocidad de pares NBA y no tratar OddsSnap como histórico de cuotas.

El preflight original permanece como borrador de consultas candidatas; la revisión adicional no implica que las consultas estén validadas contra un schema sintético ni autoriza su ejecución sobre datos reales.
