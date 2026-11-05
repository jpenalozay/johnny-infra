# Informe — Memoria de Grafos: Estado del Arte 2026 y Diseño para Johnny

**Fecha:** 2026-11-05
**Autor:** Hermes + revisión de LLM independiente (décimo hombre, SOTA grafos 2026)
**Ámbito:** elección del motor de grafo, control de acceso por rol/área, integración grafo+vectorial

---

## 1. Resumen ejecutivo

La pregunta "¿qué motor de grafo usar?" resultó ser **la pregunta incorrecta**. El hallazgo
central del estado del arte 2026 es doble:

1. **Ningún motor de grafo OSI-dedicado ofrece control de acceso por-rol real.** O bien no tienen
   RBAC en absoluto (Neo4j Community = todos admin implícitos; Oxigraph = sin auth; CozoDB = sin
   RBAC), o están archivados (Kuzu, adquirida por Apple oct-2025), o son no-OSI (FalkorDB SSPL,
   Memgraph BSL). El RBAC relacional fino **solo existe en ediciones Enterprise/pago** (Neo4j EE,
   Memgraph EE).

2. **El control de acceso vive fuera del motor, en un PDP externo** (patrón PEP/PDP de AuthZEN,
   OpenID Foundation), aplicado **antes de ejecutar** toda consulta — exactamente lo que ya
   construimos en la Fase 1 (`memoria-gateway` + PDP + scope-injector).

**Conclusión:** modelar el grafo de memoria en **Postgres + pgvector** (ya operativo), Qdrant como
memoria semántica, y el PDP como único árbitro de acceso. Costo $0, 100% OSI, sin servicio nuevo
que operar.

---

## 2. Estado del arte 2026: control de acceso en grafos

| Motor | Licencia | OSI | Control de acceso | Veredicto |
|---|---|---|---|---|
| **Neo4j Community** | GPLv3 | ✓ | NINGUNO (todos admin, 1 DB, sin roles) | viable, pero acceso 100% externo |
| **Neo4j Enterprise** | comercial | x | RBAC completo + sub-graph access control | pago, descartado |
| **Memgraph** | BSL 1.1 -> Apache 2030 | x (hoy) | RBAC fino + label-security solo Enterprise | descartado por licencia |
| **FalkorDB** | SSPLv1 | x | Redis ACL (sin RBAC relacional) | descartado (SSPL no-OSI) |
| **Kuzu** | MIT | ✓ | sin auth (embebido) | **archivado oct-2025 (Apple)** — descartado |
| **TigerGraph** | propietario | x | row-policy solo vértices | descartado |
| **Oxigraph** | Apache2/MIT | ✓ | sin auth nativa (nginx delante) | viable solo si se pide ontología/RDF |
| **CozoDB** | MPL-2.0 | ✓ | sin RBAC (datalog embebido) | viable embebido, datalog menos estándar |
| **Postgres + pgvector** | PostgreSQL | ✓ | **RBAC + RLS nativos** | ✓ recomendado (ya operativo) |

**Consenso SOTA 2026:** el control de acceso **no** se implementa dentro del motor de grafo; se
resuelve en un **PDP externo** y se aplica **antes de ejecutar**. Estándar de interoperabilidad:
**AuthZEN** (OpenID Foundation). Modelos dominantes: **ReBAC** (Zanzibar/OpenFGA/SpiceDB/Ory Keto)
y **KBAC** (Neo4j): *las relaciones SON el permiso* — "¿qué nodos puede ALCANZAR el sujeto X por
caminos permitidos?", un problema nativamente de grafo.

---

## 3. La técnica novedosa: ReBAC / KBAC

En vez de una tabla de permisos, el **grafo de autorización** responde la pregunta de acceso como
un recorrido:

```
(Usuario)-[:PERTENECE_A*]->(Area)-[:CONTIENE*]->(Recurso)
(Usuario)-[:TIENE_ROL]->(Rol)-[:PUEDE]->(Accion)
```

El PDP evalúa "¿Usuario X alcanza Recurso Y?" siguiendo aristas. Si hay camino permitido, se
habilita la lectura del embedding/entidad asociada (que vive en Qdrant por id de referencia).
**El grafo cumple doble función:** memoria de datos **Y** modelo de permisos.

---

## 4. Arquitectura de integración grafo + vectorial

```
                  +—————————————————————————————————————+
   canal (Telegram/ |   memoria-gateway (Fase 1)          |
   WhatsApp/app/CLI)|   autentica (JWT/Authentik)         |
        +——————————>|   scope-injector (fail-closed)      |
                    |        |  AuthZEN                  |
                    |        v                           |
                    |   PDP (ReBAC/KBAC):                 |
                    |   "¿qué puede ALCANZAR el sujeto?"  |
                    |        |  filtro de alcance         |
                    +————————+———————————————————————————+
                             | aplica ANTES de ejecutar
              +——————————————+——————————————+
              v                             v
      Qdrant (semántica)           Postgres+pgvector (grafo)
      entrada por embeddings       profundidad relacional multi-hop
```

**Flujo:** (1) petición de memoria -> (2) gateway autentica y resuelve identidad/área/rol ->
(3) scope-injector invoca el PDP (AuthZEN: `check` + `list-objects`) -> (4) el gateway aplica el
filtro ANTES de ejecutar (filtro de payload en Qdrant; WHERE/RLS en Postgres) -> (5) se mezclan
resultados semántico + relacional en una sola respuesta filtrada -> (6) fail-closed: sin PDP o sin
scope, deny-by-default.

---

## 5. Modelo de datos (property-graph en Postgres)

**Nodos:** `Usuario`, `Rol`, `Area` (jerárquica), `Proyecto`, `Entidad` (embedding_ref->Qdrant),
`Documento/Memoria`, `Accion`, `Recurso`.

**Aristas (dirigidas, con contexto/tiempo):**
- `(Usuario)-[:TIENE_ROL]->(Rol)`
- `(Usuario)-[:PERTENECE_A]->(Area)` — jerárquica, heredable
- `(Area)-[:CONTIENE]->(Proyecto)` / `(Area)-[:CONTIENE]->(Area)`
- `(Rol)-[:PUEDE]->(Accion)` — sobre Recurso|Area
- `(Entidad)-[:RELACIONA_CON {tipo}]->(Entidad)` — multi-hop
- `(Usuario)-[:ACCEDIO {timestamp}]->(Recurso)`

**Índices:** btree/GIN en `area_id`, `unique` en `external_id`, índice pgvector cosine en memoria.

---

## 6. Riesgos y mitigaciones

- **Recorrido multi-hop denso degrada Postgres** -> límite de profundidad + cierre transitivo materializado.
- **PDP como punto único de fallo de autorización** -> cache local de scope con TTL corto + deny-by-default.
- **Neo4j Community sin RBAC** (si se adopta dedicado) -> bloquear a nivel de red excepto el gateway.
- **Doble fuente de verdad (PDP vs aristas del grafo)** -> el grafo de permisos se deriva del PDP.
- **Multi-tenancy real exige filtro en nodos Y aristas Y embeddings** -> un filtro parcial fuga por aristas.
- **Authentik debe emitir claims estables de área/rol** -> diseñar el mapping ahora para no rehacer el scope-injector.

---

## 7. Veredicto final

> "¿Qué motor de grafo?" es la pregunta incorrecta. La autorización vive en el PDP (no en el
> motor); el motor de grafo solo aporta profundidad relacional, que Postgres ya da a la escala de
> Johnny. **Modelar el grafo en Postgres+pgvector** (RBAC+RLS nativos, $0, self-hosted), Qdrant
> como memoria semántica, PDP AuthZEN/OpenFGA como único árbitro de acceso, y elevar a Neo4j
> Community solo si la carga relacional lo exige (siempre detrás del gateway).

---

*Informe verificado contra el estado del arte 2026 (web + revisión adversarial). Las decisiones
quedan registradas en ADR-0011.*
