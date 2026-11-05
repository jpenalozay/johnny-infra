# 05 — Procesos (ciclo de vida — IEEE 12207)

> Procesos de **cómo se trabaja** (decisiones, flujo, gobernanza). La parte de **operar/desplegar/respaldar** vive en `06-operaciones/`, no aquí.

## Ciclo de vida de decisiones

1. Si una decisión afecta arquitectura → crear/actualizar un **ADR**.
2. Si es cambio de código → PR con revisión (nunca auto-merge para infra).
3. Si toca memoria/datos de negocio → registrar `area_id` en la escritura.

## Proceso de feature (Spec-Driven)

Ver `04-desarrollo/desarrollo.md`. Resumen: solicitud → especificar → planear → tareas → implementar → validar → gate único (décimo hombre + operador).

## Proceso de trazabilidad e impact assessment (TOGAF destilado)

Cuando un requisito `REQ-X` **cambia**, se ejecuta el impact assessment automático:

- El check lista qué ADR / diseño / test / componente referencian `REQ-X`.
- Los que quedan **huérfanos o contradictorios** se marcan para revisión.
- El operador decide: revisar esos artefactos, o marcar el cambio como sin impacto (con constancia).

Esto materializa el "Requirements Impact Statement" de TOGAF, pero como **salida del check**, no como documento manual.

## Proceso de documentación (agente en CI)

1. **Trigger**: PR mergeado (o cron semanal).
2. **Validar** fuente (anti prompt-injection).
3. **Scope**: `git diff`.
4. **Generate**: agente LLM produce/actualiza docs (README, API ref, llms.txt).
5. **Publish**: abre un PR de docs.
6. **Review**: humano aprueba.

## Proceso de no-envío-a-nube (gate de complejidad)

> Materializa el riesgo #1 del análisis. Todo paso se registra en auditoría.

1. **Intento local primero** (Qwen/Llama).
2. **Gate de complejidad**: derivar a nube solo si excede umbral.
3. **Sanitización obligatoria** (eliminar PII/identificadores).
4. **Auditoría**: loguear qué se envió y quién autorizó.
5. El envío a nube es la excepción, no la regla.

El criterio del umbral y la lista blanca se definen en `06-operaciones/` (pendiente).

## Proceso de control de acceso

- Empleado nuevo → rol en IdP (Keycloak/Authentik) → mapeo rol→`area_ids`.
- Agente → token TBAC de vida corta (TTL) con scope mínimo.
- Cambio de acceso → revisión (mínimo privilegio).

## Proceso de crecimiento

- Nuevo proyecto/negocio → plantilla ADR + catálogo + registro en portal (OpenProject/Plane).
- Gobernanza y roles → ver `07-gobernanza/`.
