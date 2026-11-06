---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0012: Consolidar memoria en Postgres+pgvector (eliminar Qdrant y el gateway)

## Contexto

La arquitectura previa (ADR-0008/0009/0010) tenía DOS motores vectoriales: Qdrant (memoria
semántica transversal, con `memoria-gateway` FastAPI+JWT+PDP) y pgvector (grafo en Postgres).
El usuario señaló la redundancia: "¿sería más armónico tener todo en un solo lugar?" Se re-analizó
con décimo hombre premium y estado del arte 2026.

## Decisión

1. **Consolidar TODO en Postgres + pgvector** (instancia `irene-postgres` ya operativa). Un único
   motor alberga:
   - el **grafo** (nodos/aristas) con RLS nativo;
   - los **embeddings de entidades** en la MISMA fila/tabla que sus nodos (consistencia ACID);
   - la **memoria semántica transversal** como tabla de chunks con columna `vector` + HNSW.
2. **Eliminar Qdrant** y **eliminar el `memoria-gateway`** (FastAPI+JWT) como servicio separado.
3. **Autorización = RLS nativo + PDP como fuente de política**: el PDP (ReBAC/KBAC) escribe las
   políticas; el enforcement lo hace el RLS de Postgres (`FORCE ROW LEVEL SECURITY`), que cubre
   nodos + aristas + embeddings + chunks **en una sola transacción**. Fail-closed por defecto.
4. **SQLite `state.db`/`trace.db`** queda solo para gobernanza auditada (append-only), intacto.

## Justificación (por qué no Qdrant, por qué no híbrido)

- El grafo ya vive en Postgres; sus embeddings de entidades DEBEN vivir junto a las aristas por
  consistencia transaccional → pgvector es el default **arquitectónicamente correcto**, no una concesión.
- La memoria transversal (~38 docs, <100k vectores) está **dos órdenes de magnitud** por debajo
  del quiebre 1-5M donde Qdrant empieza a justificarse.
- Dos motores vectoriales = dos planos de acceso, dos sistemas de indexación, dos backups, un sync
  job — redundancia que no compra escala.
- El cuello de botella real es la AUTORIZACIÓN por rol, que vive en el PDP y se implementa mejor
  como RLS nativo en el único Postgres que como gateway externo.

## Consecuencias

- Positivas: un solo motor, un solo backup, una sola transacción, RLS cubre todo el plano de
  acceso; $0, OSI, self-hosted.
- Negativas: pgvector sin BM25 nativo (si se necesita léxico+semántico fusionado → ParadeDB o
  reabrir Qdrant); escape a Qdrant medido si el corpus supera 1-5M o el filtrado selectivo degrada.

## Referencias

- **Supersede** ADR-0008 (Qdrant memoria local), ADR-0009 (particionado en Qdrant) y la parte
  vectorial de ADR-0010 (gateway+Qdrant). Mantiene ADR-0011 (grafo en Postgres) y el PDP/ReBAC.
- Estado del arte 2026: pgvector default correcto (<1M, datos relacionales, joins/transacciones);
  Qdrant gana solo en filtrado selectivo pesado / >1-5M / híbrido BM25 nativo.
