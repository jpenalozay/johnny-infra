# Registro de pendientes (backlog maestro)

> Registro general de TODO lo que hay que hacer. Cada pendiente puede estar además
> anclado en su documento específico (arquitectura, diseño, operaciones...), pero **aquí
> está la lista canónica** para no perder nada.
>
> Convención de estados: `[ ]` pendiente · `[x]` hecho · `[~]` en curso.

---

## Pendientes por área

### 1. Trazabilidad y auditoría (state.db / trace.db)

- [ ] **Anclar head-hash de `trace.db` a git** — mitigar el límite honesto de ADR-0005
      (un actor con escritura al archivo puede recomputar la cadena). Opciones: commit del
      head-hash tras cada append, o firma.
- [ ] **`cli.py` no debe tragar excepciones de auditoría** (`except Exception: pass`) —
      si `trace.db` falla, la mutación se aplica sin registro y sin señal. Cambiar por
      log + alerta (no bloquear, pero sí reportar).
- [ ] Reconciliar deriva auditoría↔estado: verificación que compare acciones `link` del
      event log contra tablas `requisito_*` y alerte si divergen.

### 2. Tests (cobertura)

- [ ] Tests de `generate.py` (generador) y `etl.py` (ETL).
- [ ] Tests de `cli.py` `link` / `link_adr` / `link-diseno` / `link-test` (persistencia +
      coherencia columna/tabla).
- [ ] Test del round-trip completo ETL → generate → re-ETL (donde ocurrió el bug de pérdida
      de enlaces).
- [ ] Tests de `trace_db.py` (el checker real contra BD) con una BD de prueba.
- [ ] Tests de integridad del event log frente a reescritura de `prev_hash`.

### 3. Datos / contenido (poblar la BD)

- [ ] **Requisitos NF huérfanos**: REQ-NF-01..05 tienen `origen_sol_id NULL` y descripciones
      truncadas (`.......`). Mapear una SOL o documentar que son objetivos transversales sin SOL.
- [ ] **Poblar `texto_literal`** en solicitudes — capturar el pedido palabra por palabra
      (prometido en ADR-0004), hoy solo se guarda resumen/origen.

### 4. Seguridad / robustez

- [ ] **Parametrizar/whitelistear `table`/`col` en `cli.link`** — el f-string con
      `INSERT OR REPLACE` es puerta a inyección si un caller pasa input no validado.
- [ ] **Mover chat ID de Telegram a variable de entorno** (hoy hardcodeado en `notify.py`),
      filtro PII del operador en git.
- [ ] Docs: revisar `texto_literal`/historico del operador en git (PII).
- [ ] **Rate-limiting** en `/v1/search` del gateway (evita amplificar explotación).
- [ ] **Logs de auditoría por `sub`** en el gateway (quién/qué área/qué query).
- [ ] **`control_access.json` a modo 600** (hoy 664, expone mapa de identidades/roles).
- [ ] **Systemd unit / compose service para el gateway** (inyectar `GATEWAY_JWT_SECRET` por
      EnvironmentFile; hoy se arranca a mano, sin forma canónica de producción).

### 5. Capa vectorial / memoria (Qdrant)

- [x] Qdrant levantado y asegurado (loopback + API key).
- [x] Colección de memoria transversal con embeddings fastembed/ONNX (sin torch, 384-dim).
- [x] Particionado por payload (`project_id` + `area_ids[]` + `tipo` + `estado` + `ref`) + índices keyword.
- [x] Scope compuesto (`--project` obligatorio; `--area` calificada), sin leakage.
- [x] Ingestión de `state.db` completo (38 documentos reales indexados, idempotente).
- [x] Correcciones décimo hombre: ref canónico, índice area_ids, score_threshold, imagen pineada v1.20.0.
- [ ] Sincronización automática `state.db` → Qdrant (re-ingesta al cambiar la BD, vía docs_agent/timer).
- [ ] (Opcional) híbrido dense+sparse (BM25) para Recall@100 en español con morfología rica.
- [ ] (Opcional) evaluar re-ranker multilingüe (cross-encoder) para orden fino en español.

### 6. Documentación / portal

- [ ] Migrar motor de docs a **Starlight** (ADR-0002 lo decidió; hoy usa MkDocs Material, interim).
- [ ] **Reconciliar nombres de ADR en el nav de MkDocs** — los slugs del nav (`adr/0001-stack-agntico.md`)
      no coinciden con los nombres reales de archivo (con acentos/guiones); el build emite warnings.
- [ ] OpenProject (portal PM, ADR-0003) — evaluación de despliegue cuando crezca a multi-proyecto.

### 7. Proceso / operaciones

- [ ] Documentar el ciclo completo ETL → CLI → reify en `05-procesos` (hoy el `reify` no
      incluye el paso ETL; hay que dejarlo explícito).
- [ ] CI/runner: enganchar `trace_db.py` como gate de PR (hoy corre manual/timer, no como gate).

### 8. Aislamiento + identidad multicanál (destino multi-usuario — ADR-0010)

- [x] `memoria-gateway` (`scripts/gateway.py`, FastAPI + JWT) como único punto de entrada, con PDP + scope-injector (fail-closed).
- [x] PDP local (`scripts/pdp.py`): identidad/áreas/proyectos en `control_access.json` (Fase 1).
- [x] Tests de aislamiento enforcing (`scripts/test_gateway.py`, 13 tests).
- [x] Secreto JWT de entorno (sin hardcode), exigir `exp`+`iat`, quitar tag global `docs`.
- [ ] IdP **Authentik** self-hosted como única fuente de identidad (OIDC/OAuth2) — Fase 2.
- [ ] Esquema `persona`/`area`(multi)/`rol`/`permiso` + `CHANNEL_LINK` (Telegram/WhatsApp/app/CLI → principal).
- [ ] Pairing de canales débiles (Telegram/WhatsApp) vía OTP fuera-de-banda desde el canal fuerte (app/CLI).
- [ ] Fase 2: migrar la frontera a pgvector + RLS (`FORCE ROW LEVEL SECURITY`) en Postgres dedicado.
- [ ] Auditoría de acceso por canal (quién/área/query), reusando el patrón hash encadenado de trace.db.

### 9. Memoria de grafos (decidido — ADR-0011, informe SOTA 2026)

- [x] Investigación SOTA: control de acceso en grafos es Enterprise/pago; OSI-dedicados no traen RBAC.
- [x] Decisión: modelar grafo en **Postgres + pgvector** (no motor dedicado) + PDP externo (ReBAC/KBAC/AuthZEN).
- [ ] Implementar el modelo de grafo (nodos/aristas en Postgres: Usuario/Rol/Area/Proyecto/Entidad/Accion).
- [ ] Integrar el PDP con ReBAC/KBAC (recorrido de autorización "¿qué puede alcanzar X?") sobre el grafo.
- [ ] (Opcional, solo si carga relacional lo exige) elevar a Neo4j Community detrás del gateway.

---

## Nota de método

Este backlog es la **lista canónica**. Cuando un pendiente se resuelva, marcarlo aquí Y en su
documento de origen. El décimo hombre (auditoría adversarial) se re-ejecuta tras cerrar cada
grupo de pendientes.
