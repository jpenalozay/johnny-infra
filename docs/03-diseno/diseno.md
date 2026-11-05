# 03 — Diseño

> Diseño detallado de componentes. Rellenar por componente conforme se implementa.
> Cada entrada referencia el `REQ-` que atiende y el `ADR-` que lo decide.

## Convención

Un documento de diseño describe **cómo** se resuelve un componente (no el *qué*, que es el requisito, ni la *decisión*, que es el ADR). Formato por componente:

```markdown
## Componente: <nombre>
- **Atiende:** REQ-<dominio>-<n>
- **Decidido en:** ADR-NNNN
- **Interfaces:** entrada / salida
- **Datos:** qué persiste, con qué scope (area_ids)
- **Trade-offs considerados y rechazados:** …
```

## Componentes (backlog — pendientes de diseño)

| Componente | Atiende | Estado |
|---|---|---|
| `memory.py` (remember/recall/forget) | REQ-MEM-01..03 | pendiente |
| Capa de aislamiento RLS | REQ-SEC-01/02 | pendiente |
| TBAC (token de vida corta) | REQ-SEC-03 | pendiente |
| Gate de no-envío-a-nube | REQ-INT-01 | pendiente |
| Flujo feature automático (agente) | REQ-FEAT-01 | pendiente |
| Check de trazabilidad (CI) | REQ-FEAT-02 | pendiente |

> Ningún componente se declara "diseñado" sin su `REQ-` y `ADR-`. Esto evita diseños sueltos.
