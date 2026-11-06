---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony/jlpy), Hermes + revisión de LLM independiente
---

# ADR-0002: Motor de documentación

## Contexto

Se necesita un motor de documentación open source, docs-as-code, que escale cuando el
equipo crezca (más autores, i18n, búsqueda) y que sea consumible por agentes LLM.

## Opciones consideradas

1. **Starlight (Astro)** — MIT, activo, búsqueda Pagefind sin config, i18n nativo, MCP/AI plugins, render estático rápido.
2. **MkDocs Material** — MIT, Python, búsqueda integrada. ⚠️ **Entró en "maintenance mode" (nov 2025)**: fin de features nuevas, solo fixes críticos hasta may-2027, con sucesor "Zensical".
3. **Docusaurus** — MIT, versionado + i18n nativos, ecosistema React grande.

## Decisión

Adoptar **Starlight** como motor de documentación.

Justificación: activo y con features en crecimiento (vs MkDocs en mantenimiento), búsqueda
sin servicio externo, i18n nativo, y alineado con agentes (plugins MCP/`llms.txt`). Docusaurus
queda como alternativa si se requiere versionado por release.

## Consecuencias

- Positivas: sin fecha de caducidad, $0, búsqueda offline, i18n listo para crecer.
- Negativas: versionado por release requiere plugin de comunidad (no first-party).
- MkDocs Material queda **deprecated** en este proyecto; plan de migración a Zensical no aplica (se elige Starlight).

## Referencias

- Supersede parcialmente la opción "MkDocs Material" que se evaluó en el análisis inicial.
