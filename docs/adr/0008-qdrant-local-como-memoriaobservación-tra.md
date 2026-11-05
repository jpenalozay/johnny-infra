---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0008: Qdrant local como memoria/observación transversal (fuera del plano de negocio)

## Contexto

Cada proyecto tiene su stack vectorial propio e independiente (Irene = Postgres+pgvector en
local y en nube de producción; JCH = solo transaccional; un proyecto futuro más grande tendrá
su propio Qdrant). Se propone **UN Qdrant local-only y general** que sirva como memoria
semántica transversal: indexa lo que se hace localmente (conversaciones, búsquedas de
marketing "qué fue antes/después, qué sirve", hallazgos de cada proyecto, documentación de
ingeniería), **sin** interactuar con los procesos/transacciones de los proyectos, **sin salir a la nube**.

## Decisión

1. **Dos planos vectoriales separados** (no confundir):
   - **Plano de negocio**: cada proyecto gestiona su propio motor vectorial en su propio deploy
     (en la nube o local, según el proyecto). No se toca ni se centraliza.
   - **Plano de memoria local (este ADR)**: un **Qdrant local-only** como memoria/observación
     transversal de todo lo que se hace localmente + documentación + observaciones de mejora.
2. **Qdrant, no pgvector**, para esta capa — porque es un binario local aislado, desacoplado del
   uptime de las bases transaccionales de Irene/JCH, y su multitenancy por payload + filtrado
   *dentro* del recorrido HNSW encaja con indexar muchos proyectos/sesiones transversales.
   (pgvector quedaría acoplado al Postgres de un proyecto, lo que se quiere evitar.)
3. **Docker local** (ya operativo), una única collection con `project_id` + `area_ids[]` +
   `tipo` + `estado` + `ref` en el payload para particionado/aislamiento. Embeddings locales
   (fastembed/ONNX, sin torch, sin API key de embeddings ⇒ cero fuga a la nube).
   (Nota: `session_id` no se implementa aún — se añadirá cuando se indexe memoria episódica
   por sesión, no solo documentación estática.)
4. **No reemplaza `state.db`**: SQLite sigue siendo la fuente-de-verdad *estructurada* de la
   documentación (trazabilidad/auditoría). Qdrant es la recuperación semántica transversal.

## Consecuencias

- Positivas: memoria semántica global sin acoplar producción; embeddings locales gratis; alineado
  con el plugin oficial Qdrant de Hermes.
- Negativas: un servicio de memoria más a operar (asumido: es la contraparte del "cerebro local").

## Referencias

- Supersede la lectura anterior que mezclaba esta capa con el pgvector de Irene (ADR-0001 §Vectorial
  sigue válido para el *plano de negocio* de cada proyecto; este ADR define el *plano de memoria local*).
- Estado del arte: plugin `qdrant` de Hermes (memoria semántica local, sin nube); Qdrant Edge
  (memoria on-device con shards por tipo).
