---
status: accepted
date: 2026-11-06
deciders: José Luis Peñaloza (Yony), Hermes + décimo hombre gpt-5.4 (OpenAI)
---

# ADR-0015: Memoria inteligente — temporalidad, consolidación, extracción, core memory y anti-poisoning

## Contexto

ADR-0012/0013/0014 dejaron la memoria como un **almacén correcto** (Postgres+pgvector system-of-record,
Valkey caché derivada, semantic cache), pero sin las **capas de memoria inteligente** que el estado del arte
2026 exige. Revisión de SOTA (CoALA, MemGPT/Letta, Redis Agent Memory, APEX-MEM, MOSAIC, T-Mem) + décimo hombre
premium confirmaron que el núcleo de almacenamiento es correcto, pero faltaban capacidades por encima del storage.

## Decisión

1. **Temporalidad** (`valid_at`/`invalid_at`) en `entidades`, `chunks` y `aristas` (grafo temporal,
   APEX-MEM). Función `memoria.invalidar(ref)` SECURITY DEFINER retracta el hecho en entidad+chunk,
   con scope por identidad.
2. **Consolidación/summarización** (patrón Letta/Redis "FIFO + recursive summary"): `conversaciones.resumen`
   + `mensajes.consolidado`. `memoria.set_resumen()` marca consolidado **exactamente** los mensajes con
   `ts <= cutoff` (race-safe: un mensaje llegado durante el resumen no se marca). Clave completa
   `(project_id, area_id, thread_id)` también para root.
3. **Extracción automática sesión→hecho** (patrón Redis Agent Memory "asynchronous extraction"):
   `memoria.agregar_hecho()` + `conversacion.extraer_hechos()` con resumidor/extractor inyectables.
4. **Core memory** (working memory in-context, patrón Letta "memory blocks"): tabla `core_memory` +
   `core_append`/`core_replace`, sub derivado de `session_user` (sin impersonación).
5. **Detección de conflicto en save-time** (patrón MOSAIC): `extraer_hecho()` cruza contra el vecino
   semánticamente más similar y reporta conflicto. Límite honesto: es cosine-only (umbral 0.95), evadible
   por paráfrasis; comparación por sujeto/slot queda Fase 2.
6. **Anti-poisoning de Valkey**: cada entrada se firma con HMAC-SHA256 (secreto = `VALKEY_PASSWORD`).
   `read()` valida cada entrada; si una falla, descarta TODO el hot cache y cae a Postgres (ADR-0014 cumplido).
   Límite honesto: protege contra corrupción/forja ciega, **no** contra un actor con acceso al código/secreto
   local (el secreto vive en el mismo proceso que expone `_signar`).
7. **Merge de memorias redundantes** (SOTA Hybrid Curation-Consolidation): `memoria.fusionar(origen,destino)`
   (merge manual, valida scope de origen Y destino, race-safe con advisory lock) y `memoria.consolidar(umbral)`
   (consolidación offline: fusiona SOLO duplicados exactos y marca `conflicto_con` en similares-distintos,
   sin mezclar contradicciones; umbral validado [0,1]). TTL del hot cache configurable vía `WORKING_TTL`.

## Consecuencias

- Positivas: memoria que no solo archiva sino que resume, extrae, retracta y detecta contradicciones; el
  read-path de Valkey ya no puede mentir frente a Postgres.
- Negativas: más superficie (temporalidad, resumen, conflicto) que calibrar; el umbral de conflicto y el
  HMAC local son defensas honestas, no absolutas.

## Referencias

- Extiende ADR-0012 (memoria Postgres), ADR-0013 (caché/estado) y ADR-0014 (conversación, ahora con HMAC).
- SOTA 2026: CoALA (working/long-term), Letta (core/recall/archival + recursive summary), Redis Agent
  Memory (session + auto-extraction), APEX-MEM (property graph temporal), MOSAIC (conflict detection), T-Mem.
