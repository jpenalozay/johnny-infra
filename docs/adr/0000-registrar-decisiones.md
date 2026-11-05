---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony/jlpy), Hermes + revisión de LLM independiente
---

# ADR-0000: Registrar decisiones de arquitectura con MADR

## Contexto

El proyecto Johnny crecerá en complejidad (múltiples agentes, empleados, áreas). Se necesita
un mecanismo para registrar decisiones de arquitectura de forma trazable y automatizable,
siguiendo mejores prácticas de industria (docs-as-code).

## Decisión

- Adoptar **ADR** (Architecture Decision Records) como mecanismo de registro de decisiones.
- Formato **MADR** (Markdown Any Decision Record) con **frontmatter YAML** obligatorio.
- Estados canónicos en inglés lower-case: `proposed`, `accepted`, `deprecated`, `superseded`.
- Numeración secuencial `NNNN` (4 dígitos) por archivo `adr/NNNN-titulo-corto.md`.
- Herramienta: `adr-tools` (o `log4brains`) para gestionar y publicar los ADR.
- Toda decisión de arquitectura DEBE generar/actualizar un ADR; las decisiones ya aceptadas no se re-derivan.

## Consecuencias

- Positivas: trazabilidad completa, los agentes leen `adr/` antes de proponer cambios.
- Negativas: sobrecarga leve de proceso por cada decisión (aceptable; es el costo de la coherencia).

## Referencias

- Superseded por ninguna; es la decisión fundacional.
