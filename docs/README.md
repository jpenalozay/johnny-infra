# Johnny — Plataforma agéntica: documentación de ingeniería

> Repositorio único de documentación de ingeniería para el stack agéntico **Johnny**.
> Estructura basada en **ISO/IEC/IEEE 42010** (descripción de arquitectura), **IEEE 12207** (ciclo de vida software), **TOGAF ADM** (Requirements Management, como inspiración) y **docs-as-code** (Markdown en git).
> Todo es **Markdown plano versionado**. Motor de publicación decidido: **Starlight** (`ADR-0002`); hoy se sirve con **MkDocs Material** como interim (migración pendiente en el backlog). Portal PM: `ADR-0003`.

---

## Cómo está organizado

```
docs/
├── README.md                  ← este índice
├── llms.txt                   ← índice token-eficiente para agentes LLM
├── adr/                       ← Architecture Decision Records (MADR)
├── 00-solicitudes/            ← solicitudes (origen literal de cada pedido)
├── 01-requisitos/             ← requisitos + trazabilidad (con estado)
├── 02-arquitectura/           ← descripción de arquitectura (ISO 42010)
├── 03-diseno/                 ← diseño detallado de componentes
├── 04-desarrollo/             ← flujo spec-driven + mapeo a código
├── 05-procesos/               ← procesos (ciclo de vida, impacto)
├── 06-operaciones/            ← despliegue, servicios, backup
├── 07-gobernanza/             ← roles, décimo hombre, aprobación
└── templates/                 ← plantillas (ADR, C4, requisito, solicitud)
```

---

## La cadena completa (de la solicitud al código)

```
00-solicitudes (SOL-n, texto literal del pedido)
  → 01-requisitos (REQ-…, con estado draft→approved→satisfied→deprecated)
  → 02-arquitectura (ISO 42010) + adr/ (decisiones)
  → 03-diseno (cómo, por componente)
  → 04-desarrollo (flujo spec-driven + test por REQ)
  → 05-procesos (impact assessment cuando cambia un REQ)
  → 07-gobernanza (décimo hombre + aprobación)
```

**Regla de oro:** nada queda suelto. Un requisito `approved` debe estar amarrado a arquitectura → diseño → test. El origen de cada requisito es una **solicitud escrita literal**.

---

## Convenciones (mejores prácticas de industria)

1. **Docs-as-code**: Markdown plano, en git, revisión por PR. Nada en CMS cerrado.
2. **Una fuente de verdad por tema** (no copias duplicadas).
3. **Trazabilidad**: solicitud → requisito → ADR → diseño → test. Por ID, no por posición. La matriz se **genera** (no se edita a mano): `01-requisitos/trazabilidad.md`.
4. **Diagramas C4** en Mermaid, inline en `02-arquitectura/`.
5. **Idioma**: español; identificadores/commands sin traducir.
6. **`llms.txt`** se mantiene actualizado.
7. **ADRs** en MADR con frontmatter YAML y estados lower-case (`proposed/accepted/deprecated/superseded`).
8. **Requisitos** con ciclo de vida de estado y origen (`SOL-`).
9. **Décimo hombre**: todo artefacto relevante pasa por una LLM independiente + búsqueda web (ver `07-gobernanza`).

---

## Estado de las decisiones (resumen ADR)

| ID | Tema | Estado |
|---|---|---|
| ADR-0000 | Registrar decisiones con MADR | accepted |
| ADR-0001 | Stack agéntico self-hosted | accepted |
| ADR-0002 | Motor de documentación (Starlight) | accepted |
| ADR-0003 | Portal PM (OpenProject vs Plane) | proposed |
| ADR-0004 | Método Spec-Driven + trazabilidad | accepted |
| ADR-0005 | Trazabilidad y auditoría en SQLite | accepted |
| ADR-0006 | Agente de documentación + alertas | accepted |
| ADR-0007 | BD como fuente de verdad (living-doc) | accepted |
| ADR-0008 | Qdrant local (memoria transversal) | superseded por ADR-0012 |
| ADR-0009 | Particionado y acceso (Qdrant) | superseded por ADR-0012 |
| ADR-0010 | Aislamiento real + identidad federada | accepted |
| ADR-0011 | Grafo en Postgres+pgvector | accepted |
| ADR-0012 | Consolidar memoria en Postgres+pgvector | accepted |
| ADR-0013 | Caché Valkey + semantic cache | accepted |
| ADR-0014 | Historial conversación cache-aside | accepted |
| ADR-0015 | Memoria inteligente (temporalidad, etc.) | accepted |
| ADR-0016 | Telegram multi-tema (aislamiento por chat) | accepted |

---

## Índice

- **Solicitudes** → `00-solicitudes/`
- **Requisitos** → `01-requisitos/` (+ trazabilidad)
- **Arquitectura** → `02-arquitectura/arquitectura.md` (C4 inline)
- **Diseño** → `03-diseno/`
- **Desarrollo** → `04-desarrollo/`
- **Procesos** → `05-procesos/`
- **Operaciones** → `06-operaciones/`
- **Gobernanza** → `07-gobernanza/`
- **Decisiones** → `adr/`
- **Plantillas** → `templates/`
