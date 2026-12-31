# WolfEdge — mapa de alcance multideporte y reintegración

**Fecha:** 31 de diciembre de 2026  
**Rama:** `staging/p0-security`  
**Estado:** auditoría estática de código/roadmap; no es una validación de rendimiento.

## 1. Alcance confirmado en el código

El núcleo histórico compartido declara cinco deportes: `NFL`, `NBA`, `MLB`, `SOC` y `NHL`. El orden configurado es SOC, NBA, NHL, MLB y NFL. La prioridad temporal de desarrollo de shadow/evaluación sigue siendo SOC y NBA; esto no elimina los otros tres deportes del alcance de WolfEdge.

## 2. Separación entre producto general y etapa actual

| Deporte | Núcleo histórico compartido | Motor shadow independiente | Prioridad actual |
|---|---|---|---|
| SOC | Sí | Sí — xG/scoreline | Prioridad |
| NBA | Sí | Sí — efficiency/pace | Prioridad |
| NFL | Sí | No registrado | Reintegración posterior |
| MLB | Sí | No registrado | Reintegración posterior |
| NHL | Sí | No registrado | Reintegración posterior |

La presencia en el núcleo histórico no equivale a tener un motor moderno, un contrato de datos versionado, evaluación OOS o calibración independiente aprobada. El registro shadow actual acepta solo SOC/NBA y debe seguir fallando cerrado para deportes no implementados.

## 3. Dependencias específicas observadas

- **NFL:** el pipeline histórico requiere confirmación explícita y fresca de quarterback titular para habilitar sus rutas de predicción.
- **NHL:** el pipeline histórico requiere confirmación explícita y fresca de portero titular.
- **MLB:** aparece en el núcleo de ratings compartido, pero esta revisión no identifica un motor shadow específico de MLB ni un contrato versionado comparable al de NBA.
- **SOC:** cuenta con rutas específicas xG, scoreline, shadow collection y evaluación 1X2.
- **NBA:** cuenta con observaciones de box score, ratings de eficiencia/pace y walk-forward de puntos; el mapping fixture/venue sigue bloqueando una colección shadow conectada a fixtures internos.

Estas observaciones son inventario de código, no afirmaciones sobre cobertura o calidad actual de proveedores.

## 4. Riesgos de reintegración

1. No trasladar coeficientes, escalas, calibradores ni umbrales SOC/NBA a NFL/MLB/NHL.
2. No tratar el motor histórico compartido como evidencia de calidad OOS.
3. No habilitar mercados live por el simple hecho de que el pipeline legacy reconozca el código del deporte.
4. No asumir que una fuente cubre un deporte/competición por ausencia de errores o por tener un cliente configurado.
5. Mantener namespaces de fixture, equipo y jugador completos por proveedor y deporte.
6. Exigir contexto específico del deporte: NFL QB, NHL goalie, MLB pitcher/bullpen/lineup y sus respectivos timestamps y fuentes; no reutilizar un único factor contextual genérico.
7. La reintegración debe ser modular y no bloquear la consolidación SOC/NBA, pero tampoco introducir dependencias que hagan imposible añadir los otros deportes después.

## 5. Secuencia propuesta para cada deporte pendiente

1. Inventario de fuentes, contratos, licencias, cobertura y timestamps; sin llamadas ni créditos hasta autorización.
2. Identidad canónica de competición/temporada/fixture/equipo/jugador y crosswalk namespaced.
3. Contrato de observación append-only y reader as-of con estados de cobertura.
4. Definición de mercados/labels y evidencia de resultado.
5. Motor específico del deporte con inputs reproducibles y abstención fail-closed.
6. Tests sintéticos de temporalidad, identidad, duplicados, correcciones, missingness y casos especiales.
7. Shadow-only y evaluación rolling-origin independiente.
8. Calibración y comparación contra baseline solo tras evidencia OOS suficiente.
9. Revisión manual y gate de activación independiente.

## 6. Reglas de compatibilidad del registry

- El registry shadow conserva solo los motores implementados y versionados.
- Deporte desconocido o sin motor registrado debe devolver error/abstención, nunca fallback al motor SOC, NBA o al legacy shared formula.
- Cada motor debe declarar deporte, versión de modelo, versión de inputs, mercados admitidos y requisitos de datos.
- La calibración se separa por deporte y mercado.
- La UI futura consumirá outputs versionados y reason codes; no implementará cálculos deportivos en frontend.

## 7. Gates

- [ ] Aprobar orden y criterios de reintegración de NFL, MLB y NHL cuando SOC/NBA alcancen sus gates.
- [ ] Inventariar contratos/fuentes/licencias y cobertura por cada deporte sin consumir créditos.
- [ ] Definir modelos, mercados y labels específicos, sin reutilizar coeficientes de otros deportes.
- [ ] Crear contratos as-of e identidad para cada deporte.
- [ ] Añadir tests y evaluación rolling-origin independiente.
- [ ] Mantener shadow-only hasta revisión y aprobación manual.

## 8. Estado

Auditoría estática. No se añadieron motores, adapters, modelos, features, fuentes, llamadas a proveedores, backfills, créditos, migraciones, UI, stakes ni deployments. El alcance de cinco deportes permanece intacto; SOC/NBA son la prioridad temporal de implementación.
