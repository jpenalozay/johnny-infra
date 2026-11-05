# 04 — Desarrollo (flujo de feature y mapeo a código)

> El flujo Spec-Driven que convierte una solicitud en código, y cómo se mapea la traza a las funciones.

## Flujo Spec-Driven (Specify → Plan → Tasks → Implement → Validate)

```
Solicitud (SOL-<n>, texto literal del pedido)
  → 1. Especificar: REQ-<dominio>-<n> (user story + criterios de aceptación + "must-not")
  → 2. Planear: ADR-<n> si toca arquitectura + design.md (cómo)
  → 3. Tareas: unidades de ~2h, test-first, "agent-sized"
  → 4. Implementar: código + test
  → 5. Validar: test contra criterios de aceptación
  → [gate único] décimo hombre (LLM independiente) + operador raíz aprueba
```

## Mapeo a código (la traza anclada a tests, NO a comentarios)

El enlace código↔requisito va en el **nombre del test**, que es comprobable:

- `test_req_sec_01_...` o `@pytest.mark.req("REQ-SEC-01")`
- Regla: **todo requisito `approved` debe tener al menos un test** con su ID en el nombre/mark.

`# REQ-` en comentario puede existir como metadato legible, pero **no es el mecanismo primario** (los comentarios se pudren).

## Ceremonialidad (umbral — no todo es ciclo completo)

| Tipo de cambio | Artefactos |
|---|---|
| Cambio de contrato (API/comportamiento/aislamiento) | ciclo completo (REQ + ADR + design + test) |
| Bugfix / refactor / estilo / config | código + test, traza ligera (sin ADR obligatorio) |

## Reglas de desarrollo

1. **Test-first**: el test se escribe antes del código, enlazado al REQ.
2. **Un PR = una tarea** revisable.
3. Si al implementar la spec resulta estar mal: **cambiar la spec primero, luego el código**.
4. El estado del requisito avanza `draft → approved → satisfied` cuando su test pasa.

## Nota sobre repos

El código real vive en `hermes-home/hermes-agent/` y `johnny/orb/` (repos/proyectos aparte). La traza de IDs (`REQ-`) se aplica en esos repos. `johnny-infra/` es el repo de **documentación y decisiones**; los `REQ-` nacen aquí y referencian tests que viven en los repos de código.
