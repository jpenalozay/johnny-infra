---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0007: Base de datos como fuente de verdad (living documentation estricta)

## Contexto

La documentación era docs-as-code (Markdown a mano en git). Se decide pasar a
**living documentation**: la BD es la fuente de verdad de TODO (estado estructurado
Y prosa larga), y los `.md`/diagramas son **proyecciones generadas**, no editables a mano.

## Decisión

1. **Living-doc ESTRICTA**: todo nace de la BD. La prosa larga (diseño, arquitectura,
   gobernanza, procesos, operaciones) se modela como **bloques de contenido** en la BD
   (tabla `documentos`), no como archivos a mano.
2. **Dos bases separadas**:
   - `trace.db` — auditoría inmutable (event log append-only con hash encadenado, ADR-0005).
   - `state.db` — **estado mutante** (solicitudes, requisitos, adrs-metadata, relaciones,
     documentos-prosa). Nunca se recicla `events` para el estado.
3. **Esquema normalizado** (no texto con convenciones de línea): columnas + FKs reales.
4. **Los `.md` generados son proyecciones**: los escribe `generate.py` desde `state.db`,
   están trackeados en git (para revisión diffeable, no como fuente), y **no son editables
   a mano**. La verificación de hash del contenido está en la BD (columna `content_hash` de
   `adrs`); la proyección `.md` se compara por round-trip (REQ en BD == REQ en .md), no por hash
   de archivo. No afirmar "gitignored + hash-verificados": eso no se implementó.
5. **ADRs**: contenido de la Decisión inmutable + metadatos/estado/relaciones en `state.db`,
   con hash del contenido. El `.md` del ADR es proyección generada.
6. **SQLite** (no Postgres) para `state.db` — monousuario, cero ops, volumen pequeño (18 REQ).
7. **No adoptar `cod-doc`** (dominio distinto): componer propio (ETL + generador).
8. **Trazabilidad reimplementada contra la BD** (no la proyección, para no ser tautológica);
   `trace_db.py` es la única validación; `trace.py` queda **deprecado** (legacy tautológico).

## Consecuencias

- Positivas: una sola fuente de verdad, drift detectable, trazabilidad relacional real.
- Negativas: más complejidad que editar 4 .md; asumida conscientemente por el crecimiento previsto.

## Referencias

- Supersede/afina ADR-0005 (que solo cubría auditoría, no fuente de verdad de estado).
- Relacionado: ADR-0004 (método SDD), ADR-0001 (stack).
