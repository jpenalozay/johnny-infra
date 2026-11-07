---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente (SOTA grafos 2026)
---

# ADR-0011: Memoria de grafos en Postgres+pgvector (no motor dedicado) + PDP como único árbitro de acceso

## Contexto

Se necesita una capa de **memoria de grafos** para la plataforma (usuarios con roles/áreas/
restricciones distintas), integrada con la capa vectorial (Qdrant/pgvector). Se investigó el
estado del arte 2026 sobre control de acceso en grafos.

## Decisión

1. **NO adoptar un motor de grafo dedicado ahora.** La pregunta "¿qué motor de grafo?" es la
   pregunta incorrecta: todo motor OSI-dedicado o bien carece de control de acceso (Neo4j
   Community GPLv3 = todos admin implícitos, sin roles; Oxigraph Apache2/MIT = sin auth; CozoDB
   = sin RBAC) o está archivado (Kuzu, Apple oct-2025) o es no-OSI (FalkorDB SSPL, Memgraph BSL).
   Los que SÍ tienen RBAC relacional fino son Enterprise/pago (Neo4j EE, Memgraph EE).
2. **Modelar el grafo de memoria en Postgres + pgvector** (ya operativo en el stack, RBAC+RLS
   nativos, $0, self-hosted): nodos/aristas como tablas, recorridos multi-hop vía CTEs recursivos.
3. **El PDP externo es el único árbitro de acceso** (patrón PEP/PDP de AuthZEN): resuelve
   ReBAC/KBAC ("¿qué nodos puede ALCANZAR el sujeto X?") y el gateway lo aplica ANTES de toda
   consulta, sobre vectorial Y grafo. Fail-closed.
4. **Qdrant** sigue como memoria semántica transversal (entrada por embeddings); **grafo**
   (Postgres) aporta profundidad relacional multi-hop. Ambos detrás del mismo `memoria-gateway`.
5. **Camino de crecimiento:** elevar a **Neo4j Community** (GPLv3) solo si la carga relacional lo
   justifica, siempre detrás del gateway y nunca expuesto (sin RBAC nativo).

## Consecuencias

- Positivas: $0, 100% OSI, sin servicio nuevo que operar/respaldar/asegurar; autorización unificada
  en el PDP ya diseñado (ADR-0010).
- Negativas: recorrido multi-hop en Postgres puede degradarse con grafos densos (mitigar con
  límite de profundidad + cierre transitivo materializado).

## Referencias

- Extiende ADR-0010 (aislamiento + identidad). Estado del arte 2026: AuthZEN (OpenID), ReBAC
  (Zanzibar/OpenFGA), KBAC (Neo4j); híbrido vectorial+grafo como estándar.

## Nota de reconciliación (ADR-0012)

El **PDP externo** y el **`memoria-gateway`** descritos en los puntos 3 y 4 fueron **eliminados** en
ADR-0012: la autorización pasó a ser `session_user` + RLS FORCE + funciones SECURITY DEFINER dentro
de Postgres, sin servicio intermedio ni `pdp.py`. Sigue vigente: "no motor de grafo dedicado" y
"grafo modelado en Postgres+pgvector".
