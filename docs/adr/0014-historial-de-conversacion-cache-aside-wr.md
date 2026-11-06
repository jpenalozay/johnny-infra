---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0014: Historial de conversación — cache-aside + write-through (Postgres única verdad, Valkey caché derivada)

## Contexto

El usuario propuso: "conversaciones como fuente de verdad/auditoría en pgvector, y el historial
completo para respuesta rápida también en Redis/Valkey". Se analizó con décimo hombre + SOTA 2026.

## Decisión

1. **Postgres+pgvector es el ÚNICO system-of-record** del historial conversacional (contenido, role,
   ts, area_id, project_id, embeddings). RLS FORCE + función SECURITY DEFINER (patrón ADR-0012).
   Append-only durable = base de la auditoría.
2. **Valkey es una caché derivada y reconstruible** (NO una segunda fuente de verdad). Patrón
   **cache-aside + write-through selectivo**:
   - **Write-path**: mensaje → INSERT en Postgres (transacción ACID) → `RPUSH` a Valkey (fire-and-forget,
     nunca bloquea) + `LTRIM` last N + `EXPIRE` (TTL configurable vía `WORKING_TTL`, default 86400s).
   - **Read-path**: `LRANGE` Valkey (hit) → si miss, `SELECT` en Postgres (fallthrough) + re-promoción opcional.
   - **Coherencia**: no hay sync bidireccional; Valkey es derivado, TTL corto, reconstruible por fallthrough.
3. **Rechazada la doble-escritura literal** (dos system-of-records): drift irresoluble, sin 2PC
   Valkey-Postgres, más código sin garantía.
4. **Auditoría**: el **historial como dato** vive en Postgres (tablas de mensajes); el **event-log
   inmutable/tamper-evident** sigue en `trace.db` (SQLite append-only, hash encadenado). Son dos
   cosas distintas — no meter el event-log en pgvector ni en Valkey.
5. **Aislamiento por rol**: en Postgres vía RLS/SECURITY-DEFINER; en Valkey por **namespace
   `conv:{project_id}:{area_id}:{thread_id}`** gobernado por el PDP/PEP (mismo scope de la identidad), con
   `requirepass` + bind loopback. Cada entrada lleva HMAC-SHA256 (secreto = `VALKEY_PASSWORD`); si una
   entrada no valida, `read()` descarta TODO el hot cache y cae a Postgres (anti-poisoning, ADR-0015).
   Límite honesto: Valkey no tiene RLS (igual que Qdrant antes) y el HMAC no resiste actor local con
   acceso al código.

## Consecuencias

- Positivas: sub-ms en hot-path sin perder las garantías ACID de Postgres; Valkey caído no rompe
  nada (fallthrough); una sola fuente de verdad.
- Negativas: un store efímero más a operar; el namespace de Valkey es enforcement disciplinar
  (PEP), no del motor.

## Referencias

- Refina ADR-0013 (la parte de conversación). Extiende ADR-0012 (patrón SECURITY DEFINER/RLS).
- SOTA 2026: ChatGPT/Google/Azure usan exactamente Redis-hot + Postgres-system-of-record con
  cache-aside + fallthrough.
