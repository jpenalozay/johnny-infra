# 07 — Gobernanza (gente + control)

> Roles, responsables y el mecanismo de décimo hombre que aplica a **todo** el ciclo.

## Roles (gente)

| Rol | Quién | Responsabilidad |
|---|---|---|
| **Operador raíz** | José Luis (Yony) | Único gate humano real de aprobación; dueño de las decisiones |
| **Área** (empleado) | personas por área (marketing/ventas…) | lee SOLO su información (REQ-SEC-01) |
| **Agente** | Hermes / orb / brazos | ejecuta el flujo Spec-Driven; no aprueba, propone |
| **Décimo hombre** | LLM independiente | revisión adversarial de cada artefacto relevante |
| **Operaciones** | persona/script | opera y respalda el stack (ver `06-operaciones`) |

> Separación de deberes: quien **propone** (agente) ≠ quien **aprueba** (operador) ≠ quien **desafía** (décimo hombre). Con un solo humano, el décimo hombre (LLM independiente) es el segundo par de ojos real.

## Décimo hombre (para todo)

1. **Cuándo aplica:** todo artefacto que cambie arquitectura, diseño o requisito `approved`, antes de `accepted`.
2. **Cómo:** delegar en una LLM **independiente** (no el mismo proceso que produjo el artefacto), en modo adversarial.
3. **Obligatorio con búsqueda web:** el décimo hombre **busca en internet las últimas tendencias** (multi-idioma, GitHub, benchmarks) antes de dar veredicto — no opina de memoria.
4. **Salida:** errores / omisiones / decisiones discutibles / riesgos / recomendaciones / veredicto. Se registra en el ADR o en el artefacto revisado.
5. **Costo bajo, valor alto:** es el único gate que exige atención humana; los demás son checks automáticos.

## Flujo de aprobación (una sola vez, no cinco)

```
solicitud (SOL) → requisito (draft) → ...ciclo... → requisito (approved)
   → [décimo hombre: revisión adversarial + búsqueda web]
   → [operador raíz: aprueba]
   → accepted / changes requested
```

## Auditoría

- Todo artefacto `accepted` registra: quién lo creó, quién lo aprobó, y el veredicto del décimo hombre.
- Si un `REQ` cambia, el `impact assessment` lista qué ADR/test/componente quedan afectados (ver `05-procesos`).
