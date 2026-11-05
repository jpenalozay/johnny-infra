---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0009: Particionado y acceso restringido en la memoria transversal (Qdrant)

## Contexto

La memoria transversal (ADR-0008) indexa documentos de varios proyectos en una única colección
Qdrant local. Se requiere que **cada consulta esté particionada** (filtrar por proyecto/área) y
que el acceso sea **restringido** (nadie puede leer datos de un tenant al que no pertenece).

## Decisión

1. **Una sola colección `memoria_transversal`** con particionado LÓGICO por payload (no una
   colección por proyecto): más simple de operar, y el filtro se aplica dentro del recorrido HNSW.
2. **Payload de partición** en cada punto:
   - `project_id` — tenant (obligatorio, escrito al indexar).
   - `area_ids[]` — pertenencia múltiple (un requisito puede tocar `requisitos` + `sec`).
   - `tipo` — `solicitud | requisito | adr | documento`.
   - `estado` — estado del artefacto (para filtrar por ciclo de vida).
   - `ref` — identificador canónico del artefacto (para reconciliar con `state.db`).
3. **Índices de payload** `keyword` en `project_id` y `tipo` para filtros rápidos (partición física
   de recorrido, no solo lógica).
4. **Acceso restringido — regla dura**: toda consulta DEBE indicar un scope (`project_id` o
   `area_id`). Sin scope → el cliente **rechaza** la consulta (no se sirve). Esto evita leakage
   por búsqueda sin contexto.
5. **ID de punto**: UUID v5 determinista del `ref` (estable entre re-ingestas), porque Qdrant solo
   acepta enteros o UUID.
6. **Embeddings**: fastembed/ONNX, sin torch (confirmado por décimo hombre, ADR-0008); modelo
   `paraphrase-multilingual-MiniLM-L12-v2` (384 dims, multilingüe).

## Consecuencias

- Positivas: aislamiento real entre proyectos verificado (buscar en `johnny-engineering` no
  devuelve datos de `irene`); recuperación particionada por área; un solo servicio de memoria.
- Negativas: el particionado lógico (no colecciones separadas) exige disciplina en que TODO
  escritor ponga `project_id` correcto — una escritura mal etiquetada filtraría datos en la
  partición equivocada.

## Referencias

- Extiende ADR-0008 (memoria local) con el modelo de partición y acceso.
- Verificado: 38 documentos de `state.db` indexados; aislamiento tenant↔tenant probado.
