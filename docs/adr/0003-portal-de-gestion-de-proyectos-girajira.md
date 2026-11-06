---
status: proposed
date: 2026-11-05
deciders: José Luis Peñaloza (Yony/jlpy)
---

# ADR-0003: Portal de gestión de proyectos ("Gira/Jira")

## Contexto

Se necesita un portal de gestión de proyectos open source, self-hosted, tipo Jira, que
escale cuando haya más gente especializada (empleados por área + agentes).

## Opciones consideradas

1. **OpenProject** (GPL-3.0) — el más completo: Gantt real + planificación de recursos
   multi-proyecto + time/cost tracking + workflows personalizados + wiki por proyecto.
   ⚠️ Algunas features avanzadas (LDAP/2FA, planificación avanzada) son Enterprise pago.
2. **Plane** (AGPL-3.0, ~61k ⭐) — clon moderno de Jira/Linear: issues + cycles + modules,
   UX rápida, API e integración Git nativa. ⚠️ Sin Gantt ni plan de recursos en Community.
3. Huly / Vikunja / Focalboard — descartados (muy simples o en evolución para "crecer").

## Decisión (pendiente de confirmación)

**Propuesta: OpenProject** — criterio dominante es "crecer con planificación seria"
(Gantt + recursos + multi-proyecto). Si el criterio dominante pasa a ser "velocidad y
estética tipo Linear", entonces **Plane**.

## Criterios de cierre

- Deadline: confirmar antes de la Fase 5 (orquestación multi-agente).
- Dueño de la decisión: José Luis (Yony).

## Consecuencias

- OpenProject: curva mayor, pero único con Gantt/recursos reales en open source.
- Riesgo de doble fuente de verdad con los ADRs del repo → definir sincronización portal↔docs (ver `05-procesos`).
- Descartado Backstage (2-4 ingenieros para operar; sobre-ingeniería a esta escala).
