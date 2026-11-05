# Informe de Implementación — Plataforma de Ingeniería Agéntica "Johnny"

**Fecha:** 2026-11-05
**Autor:** Hermes (agente) + José Luis Peñaloza (operador) + revisión adversarial de LLM independiente
**Estado:** implementado y verificado (con correcciones del décimo hombre)

---

## 1. Resumen ejecutivo

Se construyó un sistema de **gobernanza de ingeniería "living-documentation"**: la base de datos
es la fuente de verdad del estado, y los documentos Markdown/diagramas son **proyecciones
generadas** (no editables a mano). A esto se suma una **capa vectorial local** (Qdrant) como
memoria/observación transversal para todos los proyectos, y una **auditoría append-only** con
hash encadenado.

Lo que distingue este sistema de un simple "docs-as-code" es que **la fuente de verdad dejó de
ser el Markdown y pasó a ser la base de datos**, con trazabilidad relacional real entre
solicitudes → requisitos → ADRs → diseño → tests.

---

## 2. Lo que se implementó (y funciona)

### 2.1 Living documentation (fuente de verdad en BD)

- **`state.db`** (SQLite) — fuente de verdad del *estado mutante*:
  - 3 solicitudes, 18 requisitos (6 dominios), 9 ADRs, 18 vínculos REQ«→»ADR, 8 bloques de prosa.
  - Tabla `logs` para operaciones imputables (actor/nivel/evento).
- **`trace.db`** (SQLite, separado) — auditoría *inmutable* (event log append-only, 36 eventos),
  con hash encadenado y `BEGIN IMMEDIATE` para cerrar el TOCTOU.
- **`etl.py`** — migración única desde snapshot congelada → BD (guarda contra re-ejecución que
  borre enlaces: ahora exige `--force`).
- **`generate.py`** — proyecta la BD a `docs/*.md` (round-trip verificado: 18 REQ en BD = 18 en .md).
- **`cli.py`** — única vía de escritura, con invariantes (no se aprueba sin diseño, no se satisface
  sin test) y transiciones de estado legales.

### 2.2 Trazabilidad no-tautológica

- **`trace_db.py`** valida contra la BD (no contra la proyección), detectando dangling, REQ sueltos
  y estados sin amarre. `trace.py` quedó **deprecado** por tautológico.

### 2.3 Documentación servida en línea

- **MkDocs Material** + servicio systemd `johnny-docs.service` en el puerto **7000**.
- Accesible vía Tailscale: **`http://100.80.27.82:7000`** (cifrado por WireGuard, sin HTTPS ni coste).

### 2.4 Agente de documentación (canal de alerta)

- **`docs_agent.py`** (DeepSeek) detecta cambios y pide decisiones; **`notify.py`** envía alertas a
  Telegram (chat `957410731`) con cola `pending/` en caso de fallo; timer systemd cada 15 min.

### 2.5 Capa vectorial local (lo más nuevo)

- **Qdrant** (`qdrant-local`, Docker) como **memoria/observación transversal** local-only:
  - **Bind a loopback** (`127.0.0.1:6333/6334`), no expuesto a la LAN.
  - **API key obligatoria** en endpoints reales (`/collections` → 401 sin key).
  - Modelo de aislamiento: `project_id` + `session_id` + `area_ids[]` en el payload.
  - **Separado del plano de negocio** (ADR-0008): no toca las BD transaccionales de Irene/JCH.

---

## 3. Lo bueno (aciertos)

1. **Separación correcta de las dos bases**: `state.db` (mutante) y `trace.db` (inmutable) — evita
   reciclar el event log como estado y viceversa.
2. **Auditoría con hash encadenado + TOCTOU cerrado** (`BEGIN IMMEDIATE`), verificado íntegro.
3. **Trazabilidad relacional real** (FKs + tabla `requisito_adr` poblada con 18 vínculos), no
   convenciones de texto frágiles.
4. **CLI único de escritura** con invariantes: impide estados ilegales (approved sin diseño,
   satisfied sin test).
5. **Decisión sólida de no acoplar a Postgres**: la gobernanza vive en SQLite independiente
   (monousuario, WAL, backup = copiar 2 archivos), y NO se reutiliza el Postgres de Irene
   (ni su pgvector) por acoplar uptime con el sandbox de desarrollo.
6. **Qdrant local asegurado**: loopback + API key, embeddings locales (sin fuga a la nube).

---

## 4. Lo malo / lo que se puede mejorar (honesto)

1. **Deriva auditoría«→»estado**: si `trace.db` falla o es read-only, `cli.py` **traga la excepción**
   (`except Exception: pass`) y aplica la mutación sin registro — rompe la imputabilidad sin señal.
2. **Límite honesto de la cadena de hash** (ADR-0005): un actor con acceso de escritura a
   `trace.db` puede recomputar toda la cadena. **Mitigación pendiente**: anclar el head-hash a git
   (commit por append) o firmar.
3. **Gaps de test**: no hay tests de `generate.py`, `etl.py`, `cli.link`, ni del round-trip
   ETL→generate→re-ETL (exactamente donde ocurrió el bug de pérdida de enlaces).
4. **Chat ID de Telegram hardcodeado** en `notify.py` (filtra PII del operador en git).
5. **Requisitos NF huérfanos**: REQ-NF-01..05 tienen `origen_sol_id NULL` y descripciones
   truncadas (`.......`) — no cumplen "todo requisito nace de una SOL".
6. **`texto_literal` no poblado**: el ETL no captura el texto literal del pedido (prometido en
   ADR-0004), solo resumen/origen.
7. **F-string con `INSERT OR REPLACE`** en `cli.link`: puerta a inyección si un caller futuro
   pasa input no validado (parametrizar/whitelistear `table`/`col`).

---

## 5. Lo novedoso (qué aporta frente al estado del arte)

1. **"Living documentation" real**, no declarada: la BD es la fuente de verdad y el Markdown es
   proyección regenerable con round-trip verificable. Referentes: el patrón `cod-doc`
   (SQLite → proyección markdown) y **Structurizr** (models-as-code, un modelo → todas las vistas).
2. **Trazabilidad no-tautológica**: validar contra la BD en vez de contra la propia proyección
   genera una verificación con poder real (detecta drift que un checker tautológico nunca vería).
3. **Dos planos vectoriales explícitos** (ADR-0008): *plano de negocio* (cada proyecto su pila)
   vs *plano de memoria local* (Qdrant transversal). Evita la antipatrón de mezclar datos
   transaccionales con memoria/episódica.
4. **Auditoría con hash encadenado + guard anti-TOCTOU** imputable a nivel de operación.

---

## 6. Tecnologías y herramientas utilizadas

| Componente | Tecnología | Licencia / Nota |
|---|---|---|
| Base de estado | SQLite (WAL) | dominio público |
| Auditoría | SQLite + hash encadenado SHA-256 | dominio público |
| Capa vectorial local | **Qdrant** (binario Rust) | Apache 2.0 |
| Motor de docs | **MkDocs Material** | MIT |
| Orquestación | **Docker** 29.6.0 | Apache 2.0 |
| Agente doc | DeepSeek (v4 pro) vía API | política no-envío |
| Alertas | Telegram Bot API | — |
| Red cifrada | **Tailscale** (WireGuard) | freemium / open core |
| STT / TTS | faster-whisper (local) / edge-tts | MIT |

### Papers / referencias consultadas

- **Qdrant** — filtrado dentro del recorrido HNSW (query-planner + índice filtrable);
  híbrido dense+sparse con `Prefetch` + `FusionQuery` (RRF); TurboQuant 4-bit (~10× menos RAM).
- **Structurizr** — "models as code": un único modelo genera todas las vistas (C4).
- **cod-doc** — SQLite como fuente → proyección markdown con detección de *doc drift*.
- **TOGAF** (solo inspiración conceptual) — ciclo de trazabilidad/gobierno y matriz de impacto.
- **MADR** — formato de ADR (Markdown Architectural Decision Records), estados en lower-case
  inglés (`proposed`/`accepted`/`deprecated`/`superseded`).
- **pgvector vs Qdrant** (benchmark 2026) — a escala monousuario con pgvector ya presente, no se
  justifica un motor dedicado para el *plano de negocio*; Qdrant aplica al *plano de memoria local*.

---

## 7. Verificación (evidencias de funcionamiento)

- ✓ **8/8 tests** unitarios pasan (`scripts/test_scripts.py`).
- ✓ **9 scripts** compilan sin error (`py_compile`).
- ✓ **ETL fidelidad OK**: SOL=3, REQ=18, ADR=9, DOC=8, TRAZ=18.
- ✓ **Trazabilidad no-tautológica** validada contra BD.
- ✓ **Auditoría íntegra**: 36 eventos, cadena de hash verificada.
- ✓ **Round-trip generador**: 18 REQ en BD = 18 en .md.
- ✓ **3 servicios systemd activos** + docs responde HTTP 200 (localhost y Tailscale).
- ✓ **Qdrant** arriba, bind loopback, API key aplicada (401 sin key), LAN no llega.

---

## 8. Siguientes pasos propuestos

1. Anclar el head-hash de `trace.db` a git (mitigar el límite honesto de ADR-0005).
2. Añadir tests de `generate.py`/`etl.py`/`cli.link` y del round-trip completo.
3. Poblar `texto_literal` en solicitudes y mapear SOL para REQ-NF-*.
4. Parametrizar/whitelistear `table`/`col` en `cli.link` (inyección).
5. Crear la colección de memoria transversal en Qdrant (embeddings fastembed locales, payload
   `project_id`/`session_id`/`area_ids[]`).
6. Mover el chat ID de Telegram a variable de entorno (quitar hardcode).

---

*Este informe refleja fielmente el estado verificado a 2026-11-05. Los números provienen de la
BD real, no de estimaciones.*
