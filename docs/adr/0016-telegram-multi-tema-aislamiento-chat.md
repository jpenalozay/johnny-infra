---
status: accepted
date: 2026-11-06
deciders: José Luis Peñaloza (Yony), Hermes + décimo hombre gpt-5.4 (OpenAI)
---

# ADR-0016: Telegram multi-grupo/tema — aislamiento por chat_id y auto-binding de topics

## Contexto

Yony debe atender un **grupo de Telegram con Temas (forum topics)**, donde cada tema es una
conversación independiente guardada por separado. El décimo hombre (gpt-5.4) auditó el diseño
inicial "thread_id → area_id" y encontró huecos críticos:

1. `leer_conversacion()`/`consolidar()`/`extraer_hechos()` filtraban por `thread_id` **pelado**,
   mezclando áreas/proyectos que comparten el mismo `thread_id` (verificado con datos de control).
2. La clave de conversación (`UNIQUE` + Valkey) no incluía `chat_id`, por lo que dos grupos con el
   mismo `thread_id` (p. ej. ambos tienen "General"=1) colisionaban.
3. `conversacion.py` no aceptaba `project_id` externo: root colapsaba a `johnny-engineering` e
   impedía enrutar un tema a otro proyecto.
4. Sin binding, el área caía silenciosamente a `general` (no fail-closed).

## Decisión

1. **Clave de conversación namespaced por chat**: `(chat_id, project_id, area_id, thread_id)` en
   `conversaciones` (UNIQUE + índice) y en la clave Valkey `conv:{chat_id}:{project}:{area}:{thread}`.
   `chat_id=0` = no-Telegram (CLI/local). Se retira el UNIQUE viejo `(project_id, area_id, thread_id)`.
2. **Tabla runtime `telegram_topic_bindings(chat_id, thread_id, project_id, area_id, topic_name,
   enabled, …)`**: fuente de verdad del mapeo topic→scope (no constante de Python, no config). RLS
   FORCE, acceso solo vía SECURITY DEFINER. Funciones `resolve_topic_binding()` y `bind_topic()`.
3. **`conversacion.py` acepta `chat_id` y `project_id` explícitos** en `add`/`read`/`consolidar`/
   `extraer_hechos`; `_resolve_proj()` deriva solo si no se pasa. Se elimina el colapso forzado a
   `johnny-engineering` para root.
4. **`leer_conversacion()` filtra por los 4 componentes exactos** (root y no-root): un tema jamás
   lee mensajes de otra área/proyecto/chat, ni siquiera con el mismo `thread_id`.
5. **Auto-binding determinista y automático (evento disparador)**:
   - `ensure_topic_binding(chat_id, thread_id, topic_name)` resuelve el binding y, si no existe, lo
     **crea automáticamente** con `area_id = slug(topic_name)` (o `tema-<thread_id>` sin nombre) bajo
     `project_id = "telegram"`. Idempotente (upsert por `(chat_id, thread_id)`).
   - `add_telegram(chat_id, thread_id, contenido, rol, topic_name)` es el punto de entrada del gateway:
     auto-bindea y escribe aislado. Así **crear un tema no requiere intervención manual**: el primer
     mensaje del tema (o el evento `forum_topic_created` del gateway, que entrega `name` +
     `message_thread_id`) dispara el amarre.
6. **Fail-closed**: `resolve_topic()` devuelve `None` si no hay binding **deshabilitado** (o ausente),
   y nunca cae a un área global. El "General" (`thread_id=1`) no tiene tratamiento especial: se
   auto-bindea a su propia área `general` bajo `project_id="telegram"`, aislada del `general` global.

## Consecuencias

- Positivas: aislamiento real entre grupos y temas (chat_id en la clave), auto-binding sin
  intervención manual, y fail-closed ante binding ausente/deshabilitado.
- Negativas: el auto-binding usa `project_id="telegram"` fijo; vincular un tema a un proyecto de
  memoria existente (p. ej. "irene") requiere un `bind_topic` explícito (extensión futura). El
  nombre del tema solo llega si el gateway lo entrega (evento `forum_topic_created` o `getForumTopic`);
  sin nombre, el área es `tema-<thread_id>`.

## Referencias

- Extiende ADR-0012 (memoria Postgres), ADR-0013 (caché/estado) y ADR-0014 (conversación).
- Telegram Bot API 9.4 (feb 2026): Private Chat Topics + forum topics en supergrupos.
- Hermes: aislamiento de sesión por `thread_id` en supergrupos con Topics; `group_topics` para
  auto-carga de skills por tema.
