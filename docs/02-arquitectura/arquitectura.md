# Arquitectura del sistema (ISO/IEC/IEEE 42010)

> Descripción de arquitectura. Diagramas C4 (Mermaid) **inline** abajo.

## Conformidad con ISO 42010

Esta descripción de arquitectura declara:

- **Stakeholders**: José Luis (Yony, operador raíz), empleados por área (marketing, ventas), agentes autónomos, y el propio sistema (requisito de coherencia).
- **Concerns** (preocupaciones): aislamiento de datos por área, latencia percibida, costo ($0 recurrente), trazabilidad de decisiones, soberanía de datos (no-envío-a-nube por defecto).
- **Viewpoints** (mapeo C4): Nivel 1 = Contexto (stakeholders externos), Nivel 2 = Contenedores (tecnologías de runtime y datastores), Nivel 3 = Componentes (detalle por servicio, pendiente).
- **Rationale**: cada decisión de arquitectura se justifica en un ADR (`adr/`).

## Vista de contexto (Nivel 1 — C4)

```mermaid
C4Context
    title Johnny — Contexto del sistema

    Person(empleado, "Empleado por área", "Marketing / Ventas / …")
    Person(yony, "José Luis (Yony)", "Operador / supervisor raíz")

    System(johnny, "Plataforma Johnny", "Orquestación multi-agente + memoria + control de acceso")

    System_Ext(llm_local, "LLM local", "Mac Studio — Ollama/MLX (Qwen/Llama)")
    System_Ext(llm_nube, "LLM nube", "DeepSeek v4 pro (razonamiento, con gate + sanitización)")

    Rel(empleado, johnny, "interactúa (scoped por área)")
    Rel(yony, johnny, "administra")
    Rel(johnny, llm_local, "volumen barato / embeddings")
    Rel(johnny, llm_nube, "razonamiento difícil (solo tras gate)")
```

## Vista de contenedores (Nivel 2 — C4)

```mermaid
C4Container
    title Johnny — Contenedores

    Person(usuario, "Usuario / empleado", "")

    System_Boundary(johnny, "Plataforma Johnny") {
        Container(orb, "johnny-orb", "Python/PyQt6", "Voz + enrutador frontal")
        Container(hermes, "Hermes", "Python", "Agente con herramientas")
        Container(memory, "memory.py", "Python", "Capa de memoria unificada: remember/recall/forget")
        Container(brazos, "Brazos", "Cursor bridge", "Inyección a IDE (Brazo 1)")

        ContainerDb(pg, "Postgres + pgvector", "SQL + vector", "Vectorial + RLS (area_ids)")
        ContainerDb(neo4j, "Neo4j Community", "Grafo", "Entidades + relaciones")
        ContainerDb(valkey, "Valkey 9", "KV/caché", "Caché semántica")
        ContainerDb(sqlite, "SQLite/Postgres", "SQL", "Historial conversacional")
    }

    Boundary(mac, "Mac Studio — zona de confianza separada") {
        System_Ext(llm_local, "LLM local", "Ollama/MLX — Qwen/Llama")
    }
    System_Ext(llm_nube, "LLM nube", "DeepSeek v4 pro")

    Rel(usuario, orb, "voz/texto")
    Rel(orb, hermes, "HTTP 8642 / SSE")
    Rel(hermes, memory, "remember/recall")
    Rel(memory, pg, "vectores + hechos")
    Rel(memory, neo4j, "entidades + relaciones")
    Rel(memory, valkey, "caché")
    Rel(orb, sqlite, "historial")
    Rel(hermes, llm_local, "inferencia local")
    Rel(hermes, llm_nube, "razonamiento (gate + sanitización)")
```

## Decisiones de arquitectura

- Stack completo: `adr/0001-stack-agntico.md`.
- Motor de docs: `adr/0002-motor-documentacion.md`.
- Portal PM: `adr/0003-portal-pm.md`.
- Los contenedores nuevos (`memory.py`, brazos) se integran en Fases 4-5 de la hoja de ruta (`STACK_AGENTICO_ANALISIS.md` §7).

## Principios

1. **Aislamiento en el motor**: el control de acceso se fuerza en Postgres (RLS `FORCE`), grafo (RBAC/area_id), caché (namespace), no en la capa de aplicación.
2. **Pertenencia múltiple**: `area_ids` (array) para dominios transversales.
3. **Temporalidad**: hechos con `valid_at`/`invalid_at`.
4. **No-envío-a-nube por defecto**: el razonamiento es local primero; derivar a nube solo tras el gate de complejidad + sanitización + auditoría (ver `05-procesos/procesos.md`).
5. **Docs-as-code**: esta descripción es la fuente de verdad; los diagramas viven junto al código.
