# 00 — Solicitudes (mapeo del origen)

> **Propósito:** cada requisito nace de una solicitud concreta del usuario, y eso debe quedar escrito tal como se pidió, **antes** de que exista ningún requisito. Esto preserva la cadena completa: *quién pidió → qué pidió (literal) → por qué medio → qué requisito generó*.

## Formato de una solicitud

Cada solicitud es un archivo `SOL-<n>.md` con:

```markdown
# SOL-<n>: <resumen corto>

- **Origen:** Telegram | Johnny (voz) | Johnny (chat) | presencial | otro
- **Fecha:** AAAA-MM-DD
- **Autor:** quién pidió
- **Texto literal:** "…lo que dijo el usuario, palabra por palabra…"
- **Interpretación:** qué se entendió (una frase)
- **Requisitos generados:** REQ-FEAT-03, REQ-GOV-01 (o "ninguno aún")
- **Estado:** abierto | convertido | descartado
```

## Reglas

1. **Siempre se escribe el texto literal** del pedido — es la evidencia de la cadena y evita reinterpretar de memoria.
2. Toda solicitud **debe** derivar en cero o más requisitos con enlace explícito.
3. Si una solicitud se descarta, se marca `descartado` con el motivo (no se borra).
4. Una solicitud puede venir por **dos canales a la vez** (ej. Telegram + Johnny); se registra cada uno.

## Solicitudes registradas

| ID | Origen | Resumen | → Requisitos |
|---|---|---|---|
| SOL-001 | Telegram | "Quiero pasar el stack a siguiente nivel (Qdrant, grafo, Redis, SQLite)" | REQ-MEM-*, REQ-NF-* |
| SOL-002 | Telegram | "Pido una feature y se crea requisito→arquitectura→diseño→código automático, todo trazable" | REQ-FEAT-01, REQ-FEAT-02 |
| SOL-003 | Telegram | "Separar procesos y operaciones; mapear cada pedido desde Telegram/Johnny" | REQ-FEAT-03, REQ-GOV-01, REQ-GOV-02, REQ-GOV-03 |

> Rellenar SOL-001/002/003 con el texto literal exacto cuando se formalice. Este es el **origen de la cadena de trazabilidad**.
