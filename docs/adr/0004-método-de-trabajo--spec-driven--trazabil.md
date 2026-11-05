---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0004: Método de trabajo — Spec-Driven + trazabilidad + décimo hombre

## Contexto

Se necesita un método de trabajo donde pedir una feature (por Telegram o Johnny) dispare
automáticamente requisito → arquitectura → diseño → tareas → código, con **trazabilidad total**
(nada suelto), y un control de calidad adversario (décimo hombre) con búsqueda web.

## Decisión

1. **Spec-Driven Development** como loop (`Specify → Plan → Tasks → Implement → Validate`),
   con **un solo gate humano real** antes del merge (no revisión en cada etapa).
2. **TOGAF ADM Requirements Management** solo como *inspiración*: el "impact assessment"
   se materializa como salida de un check automático (`impact REQ-X` lista qué artefactos toca),
   no como documento manual ni como gobernanza de organización completa.
3. **Trazabilidad por IDs generada**, anclada a **tests** (no a comentarios `# REQ-`):
   - Requisito con ciclo de vida `draft → approved → satisfied → deprecated`.
   - La matriz de trazabilidad se **genera** con un script Python propio en CI, nunca a mano.
4. **Origen de solicitudes**: todo requisito nace de una `SOL-<n>` con texto literal del pedido
   y el canal (Telegram/Johnny).
5. **Décimo hombre para todo**: cada artefacto relevante pasa por una LLM **independiente**, en
   modo adversarial, **con búsqueda en internet de últimas tendencias**.

## Consecuencias

- Positivas: cadena completa solicitud→código, trazabilidad verificable, control de calidad adversario.
- Negativas: requiere repo git (hecho) + CI + script de traza (pendiente de construir).

## Referencias

- Supersede la matriz manual previa de trazabilidad.
- Relacionado: ADR-0000 (MADR), ADR-0001 (stack).
