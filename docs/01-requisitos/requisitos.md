# Requisitos

> **Ciclo de vida:** `draft → approved → satisfied → deprecated`.
> - `draft` = propuesto, aún sin diseño/implementación (legítimamente "sin amarre").
> - `approved` = diseñado (tiene `03-diseno`) y listo para implementar.
> - `satisfied` = implementado + probado (tiene test).
> - `deprecated` = ya no aplica.
> Origen de cada requisito: `00-solicitudes/`. IDs: `REQ-<dominio>-<n>` (SEC, MEM, INT, FEAT, NF, GOV). Prioridad MoSCoW: **Must/Should/Could**.

> **Estado actual:** todos `draft` — nada está diseñado/implementado todavía (Fases 2+ del análisis). Un requisito pasa a `approved` al tener diseño real en `03-diseno`, y a `satisfied` al tener test.

## Convención de nacimiento

Todo requisito se crea con su **solicitud origen** (`SOL-<n>`) y estado `draft`. No hay requisito "de la nada": siempre hay una solicitud detrás (ver `00-solicitudes/`).

## Requisitos funcionales

### Dominio: control de acceso (SEC)
- **REQ-SEC-01** — Aislamiento por área forzado a nivel de motor (RLS/RBAC/namespace), no en prompts. Origen SOL-001. (Must) `draft`
- **REQ-SEC-02** — Pertenencia múltiple: un nodo/hecho en varios dominios (`area_ids`). Origen SOL-001. (Must) `draft`
- **REQ-SEC-03** — Agentes usan credencial TBAC de vida corta (TTL) con scope mínimo + registro de quién autorizó. Origen SOL-001. (Must) `draft`

### Dominio: memoria (MEM)
- **REQ-MEM-01** — Memoria persistente de grafo + vectorial + conversacional para agentes. Origen SOL-001. (Must) `draft`
- **REQ-MEM-02** — Temporalidad (`valid_at`/`invalid_at`) y borrado/corrección de hechos. Origen SOL-001. (Must) `draft`
- **REQ-MEM-03** — Extracción ADD-only con dedup (xxhash) y recuperación híbrida (semántico+BM25+entidad). Origen SOL-001. (Must) `draft`

### Dominio: no-envío-a-nube (INT)
- **REQ-INT-01** — Razonamiento local primero; derivar a nube solo tras gate de complejidad + sanitización + auditoría. Origen SOL-001. (Must) `draft`

### Dominio: flujo de feature (FEAT)
- **REQ-FEAT-01** — Al pedir una feature (Telegram/Johnny), se genera automáticamente requisito→arquitectura→diseño→tareas→código. Origen SOL-002. (Must) `draft`
- **REQ-FEAT-02** — Trazabilidad total: ningún requisito `approved`/`satisfied` sin amarre a diseño/test. Origen SOL-002. (Must) `draft`
- **REQ-FEAT-03** — Mapeo del origen de cada pedido (canal + texto literal). Origen SOL-003. (Must) `draft`

## Requisitos no funcionales

- **REQ-NF-01** — Todo open source (licencias OSI), self-hosted, $0 recurrente. (Must) `draft`
- **REQ-NF-02** — Latencia percibida: streaming token-a-token; TTFT p99 ≤ 500 ms local. (Should) `draft`
- **REQ-NF-03** — Observabilidad: métricas de token por área + costo + alertas de fuga. (Should) `draft`
- **REQ-NF-04** — Throughput concurrente ≥ 2 flujos sin degradación > 2×. (Should) `draft`
- **REQ-NF-05** — Caché semántica con hit-rate medido. (Could) `draft`

### Dominio: gobernanza (GOV)
- **REQ-GOV-01** — Todo artefacto pasa por un décimo hombre (LLM independiente) antes de aceptarse. Origen SOL-003. (Must) `draft`
- **REQ-GOV-02** — El décimo hombre incluye búsqueda en internet de últimas tendencias. Origen SOL-003. (Must) `draft`
- **REQ-GOV-03** — Roles definidos (operador, área, décimo hombre, operaciones). Origen SOL-003. (Must) `draft`

> Ver matriz de trazabilidad en `01-requisitos/trazabilidad.md` (generada, no manual).
