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
- [x] **`cli.py` no debe tragar excepciones de auditoría** — corregido: ahora loguea a stderr
      (`[warn] auditoría no disponible: ...`) sin bloquear la mutación. También `req_set` cierra
      la conexión con `try/finally`.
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

- [ ] **Cerrar `pg_hba.conf` de irene-postgres** — hoy en `trust` (conexión local como postgres sin
      password, falla crítica detectada por décimo hombre). Aceptado por el usuario "por ahora"
      (está trabajando); corregir luego con `scram-sha-256` + rotar `POSTGRES_PASSWORD=root` y
      `memoria_app=memoria_app`.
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

### 5. Capa vectorial / memoria (Postgres + pgvector — ADR-0012)

- [x] Migración de Qdrant → Postgres+pgvector: `memoria.py` + `schema_memoria.sql` (grafo + embeddings + chunks + RLS).
- [x] Qdrant **apagado** (contenedor conservado, no eliminado).
- [x] `memoria-gateway`/`pdp.py`/`qdrant_init.py` retirados (reemplazados por `memoria.py`).
- [x] RLS nativo por rol/área + PDP como fuente de política (fail-closed, rol `memoria_app` sin BYPASSRLS).
- [x] Ingestión de `state.db` completo (38 entidades + 38 chunks) con embedding en la misma fila.
- [x] Tests (8) de control de acceso + RLS: root ve todo, empleado aislado, fail-closed.
- [ ] Cerrar conexiones psycopg con `with` (evitar ResourceWarning en tests/large runs).
- [ ] (Opcional) híbrido dense+sparse (BM25/ParadeDB) si se necesita léxico+semántico fusionado.
- [ ] (Opcional) reabrir Qdrant SOLO si corpus >1-5M vectores o filtrado selectivo degrada (ADR-0012).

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

- [x] Frontera de aislamiento migrada a **RLS nativo de Postgres** (reemplaza gateway FastAPI+JWT).
- [x] PDP local (`control_access.json`) como fuente de política; enforcement por RLS (fail-closed).
- [x] Tests de aislamiento (8) verificando RLS por rol.
- [ ] IdP **Authentik** self-hosted como única fuente de identidad (OIDC/OAuth2) — Fase 2.
- [ ] Esquema `persona`/`area`(multi)/`rol`/`permiso` + `CHANNEL_LINK` (Telegram/WhatsApp/app/CLI → principal).
- [ ] Pairing de canales débiles (Telegram/WhatsApp) vía OTP fuera-de-banda desde el canal fuerte (app/CLI).
- [ ] Auditoría de acceso por canal (quién/área/query), reusando el patrón hash encadenado de trace.db.

### 9. Memoria de grafos (decidido — ADR-0011)

- [x] Investigación SOTA: control de acceso en grafos es Enterprise/pago; OSI-dedicados no traen RBAC.
- [x] Decisión: modelar grafo en **Postgres + pgvector** (no motor dedicado) + PDP/RLS.
- [x] Esquema de grafo creado (`memoria.entidades` + `memoria.aristas` con embedding en la misma fila).
- [ ] Integrar el PDP con ReBAC/KBAC (recorrido de autorización "¿qué puede alcanzar X?") sobre el grafo.
- [ ] (Opcional, solo si carga relacional lo exige) elevar a Neo4j Community detrás del gateway.

### 10. Caché + estado de conversación (decidido — ADR-0013)

- [x] Working-memory/sesión → **Valkey 9** (BSD); Redis/Dragonfly descartados por licencia.
- [x] Semantic cache → **custom sobre pgvector** (GPTCache descartado por maintenance+openai 0.28).
- [x] Prompt/KV-cache → **no propio** (DeepSeek server-side; KV local solo con Mac/Ollama futuro).
- [ ] Desplegar Valkey 9 en Docker (bind 127.0.0.1, allkeys-lru, sin AOF para la instancia de caché).
- [ ] Implementar semantic cache custom (tabla `cache_semantica` + lookup por área + cosine 0.90-0.95).
- [ ] Crear tablas persistentes de conversación (`conversacion`/`mensaje`/`conversacion_state`) con RLS FORCE + `memoria.leer_conversacion()`.
- [ ] Instrumentar `prompt_cache_hit_tokens`/`miss_tokens` de DeepSeek para medir ahorro del context caching.

### 11. Hallazgos décimo hombre gpt-5.4 (2026-11-05) — corregidos y pendientes

Corregidos (commit `8f77c80`):
- [x] Colisión cross-project en conversaciones → `UNIQUE(project_id, area_id, thread_id)` + clave Valkey `conv:{project}:{area}:{thread}`.
- [x] Dedupe de semantic cache → `UNIQUE(area_id, project_id, prompt_hash)` + `ON CONFLICT DO UPDATE`; `cache_lookup` determinista e incrementa `hit_count`.
- [x] Orden hot/cold inconsistente → `leer_conversacion()` devuelve últimos N en orden ascendente (coincide con Valkey).
- [x] Test no-op (`pass`) → reemplazado por fail-closed REAL (rol sin identidades ⇒ 0 filas).
- [x] Fugas de conexión SQLite en `cli.py`/`trace_db.py`.

Pendientes de DISEÑO (requieren decisión de Johnny — no se tocan sin confirmar):
- [ ] **Valkey suplanta a Postgres (poisoning)** — el read-path confía en el hot cache sin validar
      autenticidad; un mensaje forjado en Valkey se sirve aunque Postgres siga en 0. Opciones: MAC/firma
      por entrada, validar contra Postgres en hit, o bajar el claim de ADR-0014 a "caché disciplinar".
- [ ] **Bypass cross-tenant vía Valkey crudo** — la app niega el acceso, pero leer la clave Valkey directa
      entrega el secreto. Requiere ACL por tenant o instancias separadas (Fase 2). Mismo espíritu que el P1 ya anotado.
- [ ] **`pg_hba` trust dentro del contenedor** — `docker exec ... psql -U memoria_yony` entra SIN password
      (colapsa el modelo de credencial única por rol); fuera del host SCRAM sí protege. Reforzar `local`/loopback.
- [ ] **`scripts/pdp.py` NO existe** — ADR-0011/0013 lo citan como árbitro; el enforcement real es
      SECURITY DEFINER + `session_user` + `control_access.json`. Reconciliar ADRs con la implementación real.
- [ ] **ADR-0013 working-memory TTL** — el código usa TTL fijo 24h; el ADR describe 15m-4h por tipo. Alinear.
- [ ] Pruebas débiles restantes: negativas vacías en `test_seguridad_ext` (sin fixture positivo local),
      tests de integración que usan estado global (`COUNT(*) > 0`), `TestReusoConexion` no simula reuso real.
- [ ] **End-truncation del audit log** — el hash chain NO detecta borrado del final; anclar head externo (git/signature).
- [ ] **`etl.load_documentos()` lee de `docs/` (proyección), no de la snapshot** — inconsistencia de fuente:
      solicitudes/requisitos/ADRs leen de la snapshot, pero la prosa larga lee de docs/. Hoy es inocuo (archivos
      idénticos), pero frágil: si alguien edita `docs/*/x.md` a mano, el ETL lo captura y docs/ deja de ser proyección pura.
      Decisión pendiente: congelar prosa en snapshot (estricto ADR-0007) o construir un editor de bloques en state.db.

### 12. Hallazgos décimo hombre gpt-5.4 sobre memoria SOTA (2026-11-06)

Corregidos (commit siguiente):
- [x] Race en consolidación → `set_resumen` marca por `ts <= cutoff` exacto (no "últimos N"); test de race.
- [x] `set_resumen` root sub-keyed por thread_id → clave completa `(project_id, area_id, thread_id)`.
- [x] Temporalidad partida → `invalidar()` retracta también `chunks`.
- [x] Test flaky/tautológico → limpieza de fixtures + conflicto verifica ref exacto.
- [x] REQ-MEM-02 (temporalidad) → `satisfied` en mapeo.py + ADR-0015 creado.

Límites honestos documentados (NO son bugs mecánicos; requieren decisión si se quiere más):
- [ ] **HMAC Valkey no resiste atacante local** — el secreto vive en el proceso que expone `_signar`.
      Protege contra forja/corrupción ciega. Para integridad frente a actor local: firmar fuera del proceso
      o separar secreto/servicio (Fase 2). Documentado en ADR-0015.
- [ ] **Detección de conflicto evadible por paráfrasis** (umbral cosine 0.95 fijo) — para robustez real,
      comparación por sujeto/slot/tipo + paso simbólico (MOSAIC completo), no solo cosine. Fase 2.
- [ ] **Working-memory TTL** (ADR-0013 15m-4h) sigue sin implementar — Valkey conv:* usa TTL 24h fijo.
- [ ] Endurecer `read()`: `except Exception: msgs=[]` no loggea la causa del fallo de Valkey.

---

## Nota de método

Este backlog es la **lista canónica**. Cuando un pendiente se resuelva, marcarlo aquí Y en su
documento de origen. El décimo hombre (auditoría adversarial) se re-ejecuta tras cerrar cada
grupo de pendientes.
