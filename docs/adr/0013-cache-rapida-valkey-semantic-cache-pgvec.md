---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0013: Caché rápida (Valkey) + semantic cache (pgvector) + estado de conversación

## Contexto

La memoria semántica + grafo ya están consolidadas en Postgres+pgvector (ADR-0012). Faltan tres
capas: (1) caché rápida/sesión (Redis-like), (2) caché de LLM (semantic + prompt), (3) estado de
conversación entre turnos/sesiones/canales.

## Decisión

1. **Working-memory / sesión → Valkey 9** (BSD-3-Clause, Linux Foundation). No por sub-ms (el
   agente es I/O-bound), sino por **TTL nativo por-clave + Streams/pub-sub + licencia
   irre-licenciable** (fork de Redis 7.2.4, DCO sin CLA central). Redis-AGPL/SSPL/RSAL y
   Dragonfly-BSL quedan **descartados por licencia** (no-OSI o copyleft fuerte). Postgres-UNLOGGED
   cubriría monousuario pero exige escribir un sweeper de TTL y no da Streams.
2. **Semantic cache → CUSTOM sobre pgvector** (no GPTCache, que está en maintenance mode y usa
   `openai==0.28` incompatible con DeepSeek v4). Lookup = embed(query) → filtrar por área (scope
   PDP) → cosine ≥ 0.90-0.95 → devolver. ~50-100 líneas reusando fastembed ya existente.
3. **Prompt/KV-cache → NO propio.** DeepSeek en nube ya hace context-caching server-side automático
   (solo optimizamos el prefijo estable: system + herramientas DELANTE, sin reordenar). KV-cache
   local (vLLM/SGLang RadixAttention) recién aplica si el Mac Studio corre Ollama/llama.cpp.
4. **Estado de conversación → dos capas bajo el MISMO aislamiento RLS+PDP** (no puede haber un
   store de conversación con menos control de acceso que la memoria semántica):
   - **Volátil** (turno) en Valkey: Hash `agent:session:{id}` + TTL 15m-4h, loopback, efímero.
   - **Persistente** en Postgres LOGGED: `conversacion` / `mensaje` (con embedding) /
     `conversacion_state` (checkpoint/resumen), RLS `FORCE` por `area_id` + función SECURITY
     DEFINER `memoria.leer_conversacion()` espejando `memoria.buscar()`.

## Arquitectura final (4 stores de propósito claro)

| Store | Propósito | Control de acceso |
|---|---|---|
| Postgres+pgvector | memoria semántica + grafo + conversación persistente | RLS nativo + PDP |
| Valkey 9 | working-memory + sesión + event-log efímero + (cache hit index en pgvector) | loopback, monousuario |
| SQLite state/trace.db | gobernanza + auditoría append-only | monousuario |
| Authentik (Fase 2) | IdP multi-usuario | OIDC |

**Principio rector:** el PDP es el **único árbitro de acceso**, aplicado fail-closed ANTES de
ejecutar, sobre todas las capas de memoria. La caché efímera queda loopback+monousuario; si escala
a multi-usuario → namespacing por tenant + proxy.

## Consecuencias

- Positivas: TTL/Stream/pub-sub nativos; semantic cache sin framework extra; conversación con el
  mismo aislamiento que la memoria; todo OSI/$0/self-hosted.
- Negativas: un 4º store que operar (asumido por escalado); el semantic cache exige calibrar el
  umbral cosine por área para no servir near-miss incorrecto.

## Referencias

- Extiende ADR-0012 (memoria Postgres) y ADR-0010 (PDP/identidad).
- SOTA 2026: Valkey BSD default; GPTCache maintenance-mode; prompt-cache server-side del proveedor.

## Nota de reconciliación (ADR-0012)

El **PDP** citado como "único árbitro de acceso" fue **reemplazado** en ADR-0012 por la autorización
`session_user` + RLS FORCE + funciones SECURITY DEFINER dentro de Postgres (no hay `pdp.py` ni
`memoria-gateway`). El aislamiento por área/rol que este ADR exige se implementa con ese mecanismo.
