---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony/jlpy), Hermes + revisión de LLM independiente
---

# ADR-0001: Stack agéntico self-hosted de Johnny

## Contexto

Johnny es hoy un asistente local (`johnny-orb` + Hermes + brazos Cursor). Se quiere
escalarlo a una plataforma multi-agente (agentes por proyecto/negocio/área), con
empleados humanos con acceso aislado por área, LLM local, y **todo open source,
self-hosted, sin costo mensual**.

## Decisión

Se adopta el siguiente stack (ver `STACK_AGENTICO_ANALISIS.md` para el análisis completo):

| Capa | Elección | Licencia |
|---|---|---|
| Orquestación multi-agente | LangGraph (revalidar en Fase 5) | MIT |
| Grafo | Neo4j Community (alt: CozoDB) | GPLv3 / MPL-2.0 |
| Vectorial | pgvector (→ Qdrant si filtros+híbrido dominan) | Apache 2.0 |
| Caché | Valkey 9 | BSD |
| Conversación/estado | SQLite o Postgres | dominio público |
| Embeddings | nomic / bge-m3 (local) | open weights |
| LLM local | Ollama (MLX) + Qwen/Llama 70B | open weights |
| LLM razonamiento | DeepSeek v4 pro (nube, política no-envío) | API |
| Gateway modelos | LiteLLM | MIT |
| Identidad (IdP) | Keycloak o Authentik | open source |
| Lenguaje | Python (NO reescribir a Rust) | — |
| Portal/PM | OpenProject (o Plane) | GPL-3.0 / AGPL-3.0 |

## Consecuencias

- Positivas: $0 recurrente, control total, sin vendor-lock, aislamiento por área factible con RLS/RBAC/namespace.
- Negativas: complejidad operativa de múltiples motores (mitigada con arranque incremental); LLM local < LLM de nube en razonamiento duro.

## Justificación (resumen de décimo hombre)

- "Más grande ≠ mejor": pgvector gana bajo ~1-5M vectores; no adoptar motor dedicado sin medición.
- Grafo open source OSI es escaso: FalkorDB (SSPL), Memgraph (BSL), Kuzu (archivado) quedan descartados.
- No reescribir a Rust: el stack es I/O-bound; el "Rust que paga" ya está en serving (llama.cpp) y fastembed.
- Arranque incremental: un solo motor relacional + medir, antes de Neo4j/Valkey.
