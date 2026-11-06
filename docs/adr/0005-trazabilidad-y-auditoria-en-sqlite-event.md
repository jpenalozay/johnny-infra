---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0005: Trazabilidad y auditoría en SQLite (event log append-only)

## Contexto

La trazabilidad (solicitud→requisito→arquitectura→diseño→test) y la auditoría (quién, cuándo,
qué cambió) necesitan persistirse, con fechas, tiempos e inmutabilidad, sin sumar un servidor más.

## Decisión

1. **SQLite** (un archivo `trace.db`, modo WAL) para trazabilidad + auditoría.
   - Justificación: **un solo escritor** (el check de CI + operador), workload read-heavy.
   - En 2026, SQLite WAL compite con Postgres en lectura mononodo (benchmark CISO Assistant),
     con ~cero ops (backup = copiar archivo).
   - No se necesita RLS aquí (repo local, un operador) — RLS sí aplica a la memoria de negocio
     multi-área, que es **otra** capa (Postgres + pgvector, ADR-0001).
2. **Event log append-only**: tabla `events` inmutable. Una corrección es un evento nuevo,
   no una edición (event sourcing).
3. **Integridad de cadena (límite honesto)**: cada evento lleva `prev_hash` + `hash` encadenados.
   Esto detecta **corrupción accidental** y ediciones sin recomputar la cadena; **NO resiste a un
   actor con acceso de escritura al archivo** (puede recomputar toda la cadena). Para tamper-evidence
   fuerte haría falta anclar el hash-head en git o firmarlo.
4. La **matriz de trazabilidad** (`trazabilidad.md`) es **generada** por `scripts/trace.py`,
   nunca editada a mano. El check valida: sin dangling, sin requisito `approved`/`satisfied`
   sin diseño/test, sin ADR deprecado referenciado.
5. **Impact assessment** (TOGAF destilado): `trace.py --impact REQ-X` lista los artefactos
   afectados por un cambio de requisito.

## Consecuencias

- Positivas: auditoría inmutable y verificable; matriz siempre sincronizada; cero servidor extra.
- Negativas: el event log necesita un pequeño helper de escritura (hash encadenado) al integrarse
  en el flujo del agente (pendiente).

## Referencias

- Relacionado: ADR-0001 (stack), ADR-0004 (método de trabajo).
