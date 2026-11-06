---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0009: Particionado y acceso restringido en la memoria transversal (Qdrant)

## Contexto

La memoria transversal (ADR-0008) indexa documentos de varios proyectos en una única colección
Qdrant local. Se requiere que **cada consulta esté particionada** (filtrar por proyecto/área) y
que el acceso tenga una **frontera de seguridad** clara.

## Decisión

1. **Una sola colección `memoria_transversal`** con particionado LÓGICO por payload (no una
   colección por proyecto): más simple de operar, y el filtro se aplica dentro del recorrido HNSW.
2. **Payload de partición** en cada punto:
   - `project_id` — tenant (obligatorio, escrito al indexar).
   - `area_ids[]` — pertenencia múltiple (un requisito puede tocar `requisitos` + `sec`).
   - `tipo` — `solicitud | requisito | adr | documento`.
   - `estado` — estado del artefacto (para filtrar por ciclo de vida).
   - `ref` — identificador canónico del artefacto (`SOL-<id>`, `REQ-<id>`, `ADR-<id>`, `doc-<id>`)
     para reconciliar con `state.db` (UUID v5 determinista).
3. **Índices de payload** `keyword` en `project_id`, `tipo` y `area_ids` para filtros rápidos.
4. **Scope disciplinar (NO enforcement de servidor)**: el CLI exige `--project` en toda consulta
   (y `--area` debe ir calificada por `--project`, para no cruzar tenants por área). **Límite
   honesto y explícito**: esta regla vive en el CLI, no en el servidor. Qdrant no tiene autorización
   por-tenant; la **frontera de seguridad real** es la **API key + bind loopback** (monousuario):
   cualquier proceso con la API key puede hacer `scroll`/`query` sin filtro y leer todos los
   tenants. Si el sistema crece a multiusuario real, la mitigación es colecciones separadas por
   tenant o un proxy/middleware de autorización — no este CLI.
5. **ID de punto**: UUID v5 determinista del `ref` (estable entre re-ingestas), porque Qdrant solo
   acepta enteros o UUID.
6. **Embeddings**: fastembed/ONNX, sin torch (confirmado por décimo hombre, ADR-0008); modelo
   `paraphrase-multilingual-MiniLM-L12-v2` (384 dims, multilingüe).

## Consecuencias

- Positivas: recuperación particionada por proyecto/área; scope disciplinar evita búsquedas sin
  contexto; un solo servicio de memoria.
- Negativas: el aislamiento entre tenants NO es garantizado por el servidor (solo por la API key +
  loopback en el caso monousuario actual); el particionado lógico exige disciplina en que TODO
  escritor ponga `project_id` correcto — una escritura mal etiquetada filtraría datos en la
  partición equivocada.

## Referencias

- Extiende ADR-0008 (memoria local) con el modelo de partición y acceso.
- Verificado: 38 documentos de `state.db` indexados; particionado por tenant probado.
