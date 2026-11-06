# Requisitos

> **Ciclo de vida:** `draft → approved → satisfied → deprecated`.
> `draft` = propuesto · `approved` = diseñado · `satisfied` = probado · `deprecated` = no aplica.
> Origen: `00-solicitudes/`. Este archivo es GENERADO desde `state.db` — no editar a mano.

## Requisitos funcionales
### Dominio: control de acceso (SEC)
- **REQ-SEC-01** — Aislamiento por área forzado a nivel de motor (RLS/RBAC/namespace), no en prompts. Origen SOL-001. (Must) `satisfied`
- **REQ-SEC-02** — Pertenencia múltiple: un nodo/hecho en varios dominios (`area_ids`). Origen SOL-001. (Must) `satisfied`
- **REQ-SEC-03** — Agentes usan credencial TBAC de vida corta (TTL) con scope mínimo + registro de quién autorizó. Origen SOL-001. (Must) `approved`

### Dominio: memoria (MEM)
- **REQ-MEM-01** — Memoria persistente de grafo + vectorial + conversacional para agentes. Origen SOL-001. (Must) `satisfied`
- **REQ-MEM-02** — Temporalidad (`valid_at`/`invalid_at`) y borrado/corrección de hechos. Origen SOL-001. (Must) `satisfied`
- **REQ-MEM-03** — Extracción ADD-only con dedup (xxhash) y recuperación híbrida (semántico+BM25+entidad). Origen SOL-001. (Must) `approved`

### Dominio: no-envío-a-nube (INT)
- **REQ-INT-01** — Razonamiento local primero; derivar a nube solo tras gate de complejidad + sanitización + auditoría. Origen SOL-001. (Must) `draft`

### Dominio: flujo de feature (FEAT)
- **REQ-FEAT-01** — Al pedir una feature (Telegram/Johnny), se genera automáticamente requisito→arquitectura→diseño→tareas→código. Origen SOL-002. (Must) `approved`
- **REQ-FEAT-02** — Trazabilidad total: ningún requisito `approved`/`satisfied` sin amarre a diseño/test. Origen SOL-002. (Must) `approved`
- **REQ-FEAT-03** — Mapeo del origen de cada pedido (canal + texto literal). Origen SOL-003. (Must) `approved`

## Requisitos no funcionales
- **REQ-NF-01** — Todo open source (licencias OSI), self-hosted, sin costo mensual recurrente; rechaza SaaS pago y licencias no-OSI (SSPL/BSL/RSAL).. (Must) `approved`
- **REQ-NF-02** — Latencia percibida: streaming token-a-token; TTFT p99 ≤ 500 ms local; sin bloqueo percibido del operador.. (Should) `draft`
- **REQ-NF-03** — Observabilidad: métricas de tokens por área + costo + alertas de fuga de datos a nube.. (Should) `draft`
- **REQ-NF-04** — Throughput concurrente ≥ 2 flujos sin degradación > 2×.. (Should) `draft`
- **REQ-NF-05** — Caché semántica con hit-rate medido y umbral cosine calibrado por área.. (Could) `approved`

### Dominio: gobernanza (GOV)
- **REQ-GOV-01** — Todo artefacto pasa por un décimo hombre (LLM independiente) antes de aceptarse. Origen SOL-003. (Must) `satisfied`
- **REQ-GOV-02** — El décimo hombre incluye búsqueda en internet de últimas tendencias. Origen SOL-003. (Must) `satisfied`
- **REQ-GOV-03** — Roles definidos (operador, área, décimo hombre, operaciones). Origen SOL-003. (Must) `approved`

> Generado por scripts/generate.py desde state.db (fuente de verdad).