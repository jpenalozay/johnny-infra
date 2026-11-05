# Johnny — Stack agéntico self-hosted: análisis y plan (documento de decisión)

> **Estado:** ANÁLISIS SOLO (sin implementación). Consolidado de 4 rondas de investigación exhaustiva (web multi-idioma + GitHub + benchmarks de terceros) + **revisión adversaria de una LLM independiente (décimo hombre)**.
> **Última actualización:** noviembre 2026.
> **Autor:** Hermes/Yony (jlpy) + revisión LLM superior.

---

## 1. Objetivo y contexto

Pasar de **Johnny** (asistente local actual: `johnny-orb` + Hermes + brazos tipo Cursor) a una **plataforma multi-agente** con:

- Agentes por **proyecto**, por **negocio**, por **área funcional** (ventas, marketing digital), por **prototipo**.
- **Empleados humanos** supervisando, cada uno con acceso **solo a su área**.
- LLM **local** (Mac Studio 128 GB) para volumen barato + LLM en nube para razonamiento difícil.
- Todo **open source**, **self-hosted**, **sin costo mensual**.

### Restricciones duras
1. Open source de verdad (licencias OSI), local, $0 recurrente. Sin SaaS pago.
2. Aislamiento estricto por área/dominio entre agentes y humanos.
3. La laptop actual: 32 GB RAM + GTX 1060 (6 GB VRAM), CPU x86_64, Pop!_OS.

---

## 2. Anatomía actual de Johnny (punto de partida)

Tres capas hoy, sin memoria de largo plazo real:

| Capa | Qué es | Memoria actual |
|---|---|---|
| `johnny-orb` | app PyQt6 + voz (whisper→DeepSeek, edge-tts, wake "atento yony") | solo `state.json` = **últimas 6 frases** |
| Hermes | agente con herramientas (toca la laptop) | sesión + memory propia |
| Brazos | Cursor IDE (Brazo 1) + cursor-bridge (HTTP 127.0.0.1:18765) | ninguna compartida |

**Diagnóstico:** hoy **no existe** grafo, ni base vectorial, ni caché, ni memoria LLM reutilizable. Se reinventa cada conversación y se gasta token sin guardar nada.

---

## 3. Modelo de memoria (las 4 memorias + separación caché)

Separación conceptual que ordena todo el debate:

- **Memoria** (semántica, conocimiento) ≠ **caché** (optimización de costo).
- Cuatro memorias a construir: **grafo** (relaciones), **vectorial** (semántica), **LLM/conversacional** (historial + resumen), **caché** (no re-gastar token).

### Técnica de extracción (de Mem0 v3, sin Mem0)
- **ADD-only**: una sola llamada LLM extrae hechos nuevos (no diff UPDATE/DELETE).
- **Dedup por hash** estable no criptográfico (**xxhash** sobre texto normalizado — MD5 es criptográficamente roto y no aporta nada aquí). Guardar también el texto canónico para reconciliación.
- **Recuperación híbrida**: semántica (vector) + BM25 (léxico) + coincidencia de entidades, con fusión de scores.
- Usamos la *técnica*, no el producto (Mem0 OSS perdió el grafo; Letta server en retirada).

> ⚠️ **Límite del ADD-only (revisión décimo hombre):** ADD-only por sí solo no registra **temporalidad** ni maneja **contradicciones** — acumula hechos obsoletos que nunca se invalidan. Para no chocar con el requisito de borrado/corrección (GateMem), el modelo debe añadir **validez temporal** (`valid_at`/`invalid_at`) y un mecanismo de **invalidación/corrección explícita**, separando "hecho" de "conversación". Ver §5 y §9.

---

## 4. Decisiones por componente

### 4.1 Vectorial
- **Por defecto: pgvector** (ya está en Postgres). Regla práctica (no absoluta): por debajo de ~1-5M vectores es la opción racional; da **RLS nativo gratis** para aislamiento. El rendimiento se debe **validar con el workload real** (filtrado alto + híbrido), no asumir.
- **Subir a Qdrant** SOLO cuando dominen: filtros por área muy selectivos + búsqueda híbrida denso/dispersa frecuente.
  - Qdrant: Rust, **filtro aplicado DENTRO del recorrido HNSW** (grafo filtrable + query planner), híbrido nativo (dense+sparse+RRF).
  - **GPU solo para indexar** (Vulkan, Linux x86_64), **nunca para buscar** (búsqueda = CPU+SIMD). En Apple Silicon no hay aceleración GPU y no importa.
  - RAM real: ~6-7 GB por 1M vectores de 768-dim (mucho menos con TurboQuant 4-bit).

### 4.2 Grafo
Restricción "open source OSI" **filtra casi todo el mercado 2026**:

| Motor | Licencia | Estado | Veredicto |
|---|---|---|---|
| **Neo4j Community** | GPLv3 (OSI ✓) | vivo, dominante | **elegido** — Cypher, soporte |
| FalkorDB | SSPL ✗ | vivo, el más rápido GraphRAG | descartado (no OSI) |
| Kùzu/Kuzu | MIT ✓ | **archivado 2025-10** (adquirido) | ideal, pero muerto |
| CozoDB | MPL-2.0 ✓ | vivo, nicho | alternativa embebida grafo+vector |
| Memgraph | BSL ✗ | vivo | descartado (BSL + RBAC pago) |
| NebulaGraph / JanusGraph / Apache AGE | varios | estancados / sin algoritmos | descartados |

- **Decisión: Neo4j Community** + control de acceso en la **capa de aplicación** (marcar `area_id` en nodos; la API solo recorre su subgrafo).
- **Advertencia (revisión décimo hombre):** Neo4j es un **servidor JVM pesado** (RAM/CPU) y a esta escala (1 usuario + pocos empleados) **CozoDB embebido** (MPL-2.0, grafo+vector en un solo proceso) puede bastar con mucha menos operación. **Reabierto en §9 como decisión a confirmar midiendo antes.**
- Para **RAG sobre documentos** (no memoria de agentes): usar la **técnica HippoRAG 2 / LazyGraphRAG** (grafo barato en tiempo de consulta), no un motor nuevo.

### 4.3 Caché
- **Redis → Valkey 9** (fork BSD de la Linux Foundation): Redis cambió a RSAL/SSPL (no open source puro). Valkey es drop-in y trae vector search + JSON + Bloom oficiales BSD. (Nota: el argumento de migración es la **licencia BSD + compatibilidad drop-in**; la búsqueda vectorial de Valkey solo importa si se cachea semánticamente ahí, no como argumento en sí.)
- **Caché semántica:** almacena prompt+embedding+respuesta; hit ~61-73%, hasta ~73% menos costo (rango de terceros — **validar con datos propios**). Aplicar SOLO a pares idempotentes, no a conversaciones con estado.
- **Namespace por área:** `cache:{area_id}:{hash}` — nunca clave global compartida entre áreas.

### 4.4 Memoria LLM / conversacional
- **Eliminar `state.json`** (JSON plano).
- **SQLite** (o Postgres) para historial + resumen progresivo (cada N turnos, el LLM resume lo viejo). Nota: `sqlite-vec` es proyecto de **terceros** (un mantenedor) y `fts5` no genera embeddings — si ya está pgvector, no duplicar la pila vectorial; usar SQLite solo para texto/historial o bien unificar en Postgres.
- **Caché (RAM) ≠ persistencia (SQL)** — capas distintas, no mezclar.

### 4.5 LLM local
- Mac **Mini** no existe en 128 GB → **Mac Studio M4 Max / M3 Ultra (~$3,200+)**.
- 128 GB corre **Llama 3.3 70B entero** (~20-28 tok/s) y Qwen 122B / gpt-oss-120b. ⚠️ **cifra no benchmarkeada por nosotros** — validar con benchmark propio (con 2-4 flujos concurrentes) antes de comprometer la arquitectura de "volumen barato".
- **Ollama 0.19+ usa MLX en Apple Silicon**, pero **no de forma automática/universal**: el backend MLX no cubre todos los modelos ni cuantizaciones; muchos pesos (GGUF) siguen en llama.cpp. Tratar como "disponible", no "garantizado para todo".
- **Embeddings locales:** nomic-embed-text / bge-m3. ⚠️ **Los embeddings NO se generan con el LLM conversacional de 70B** — se generan con el modelo de embedding dedicado. Capas de cálculo distintas.
- **Dos capas:** local (Ollama) para volumen barato + **DeepSeek v4 pro (nube)** para razonamiento difícil. El LLM local de ~70-120B **no reemplaza** al de razonamiento principal.
- **Gateway:** LiteLLM (un endpoint, enruta local↔nube).

### 4.6 Orquestación multi-agente
- **LangGraph** (MIT): jerarquías, checkpoint, pausa/reanudar. Elegido.
- **Advertencia (revisión décimo hombre):** LangGraph arrastra **todo el ecosistema LangChain** solo para orquestar. Alternativa más ligera (cola de trabajos persistente + orquestador mínimo, o el propio runtime de Hermes) **no fue comparada**. Se mantiene LangGraph por el checkpoint/estado, pero **justificar la dependencia antes de Fase 5**.
- CrewAI solo para prototipos rápidos. AutoGen **archivado** (no usar).

---

## 5. Control de acceso (agentes + empleados humanos)

**Principio rector (DevRev/Oso/TrueFoundry 2026): el acceso se fuerza en la capa de datos, ANTES de recuperar — nunca en prompts ni en filtros de lectura.**

Modelo en capas:

| Modelo | Para | Cómo |
|---|---|---|
| **RBAC** (roles) | empleados humanos (marketing, ventas…) | rol fijo por área |
| **TBAC** (task-based) | agentes | paquete de permisos mínimo + credencial TTL corto + registro de quién autorizó |
| **ABAC** | contexto dinámico | atributos (hora, dispositivo, costo) en runtime |

**Cómo se fuerza en cada motor:**
- **pgvector:** Row-Level Security con `FORCE ROW LEVEL SECURITY` (obligatorio). El filtro aplica **incluso al search vectorial**.
- **Grafo:** RBAC nativo básico + modelar `area_id` en nodos + control en capa de acceso (Neo4j Community no tiene PBAC fino gratis).
- **Caché:** namespace por `area_id`.

**Regla de oro:** `area_id`/`proyecto_id` se graba **en el momento de escribir** el dato; nunca se calcula al leer.

> ⚠️ **Corrección crítica (revisión décimo hombre):** un **único `area_id` por nodo NO cubre dominios transversales** (ej. marketing toca varios negocios, que el propio dibujo de jerarquía contempla). Modelar **pertenencias múltiples** desde el día uno:
> - Vector: `area_ids TEXT[]` + política `USING (area_ids && current_setting('app.area_ids')::text[])` (o `= ANY(...)`).
> - Grafo: arista de pertenencia `(:Nodo)-[:EN_AREA]->(:Area)` en lugar de un atributo único.

### Advertencia de benchmark (GateMem, arXiv 2606.18829, junio 2026)
Ningún método existente satisface utilidad + acceso + borrado a la vez. → Diseñar el aislamiento y el **borrado** desde el día uno, no añadirlos después.

### Jerarquía de dominios (modelo)
```
Organización
 ├─ Negocio A (Irene)
 │   ├─ Proyecto 1
 │   └─ Proyecto 2
 ├─ Negocio B (JCH)
 └─ Área funcional (marketing, ventas)   ← corta transversalmente → pertenencias múltiples
```
- Empleado marketing → ve solo `area_ids = [marketing, …]`.
- Agente de proyecto → token temporal con `proyecto_id=X`.
- Tú (root/supervisor) → todo.

---

## 6. Stack final consolidado

| Capa | Elección | Estado |
|---|---|---|
| Orquestación | **LangGraph** (revalidar Fase 5) | MIT, jerarquías + checkpoint |
| Grafo | **Neo4j Community** (alt: CozoDB, a confirmar) | GPLv3 / MPL-2.0 |
| Vectorial | **pgvector** (→ Qdrant si exigen filtros+híbrido) | Apache 2.0 |
| Caché | **Valkey 9** | BSD |
| Conversación/estado | **SQLite o Postgres** | dominio público |
| Embeddings | **nomic/bge-m3 local** (a decidir por español) | open weights |
| LLM local | **Ollama (MLX) + Qwen/Llama 70B** | open weights |
| LLM razonamiento | **DeepSeek v4 pro (nube, con política de no-envío)** | API (costo por uso) |
| Gateway modelos | **LiteLLM** | MIT |
| Identidad (IdP) | **Keycloak o Authentik** (por definir) | open source |

Todo local y $0 excepto el LLM de razonamiento en nube (costo variable por uso, no suscripción).

---

## 7. Cómo vamos a proceder (hoja de ruta, SOLO análisis)

**Fase 0 — (este documento).** Análisis + decisión. Sin implementar.

> **Ajuste de arranque (revisión décimo hombre):** Fase 1 debe ser **incremental de verdad** — arrancar con **un solo motor relacional (Postgres + pgvector + fts)** y **medir el volumen real** de un usuario durante semanas **antes** de introducir Neo4j (grafo dedicado) y Valkey (caché semántica) como servicios aparte. El grafo puede modelarse como tablas relacionales inicialmente. Evita sobre-ingeniería de 5 servicios para un state.json.

**Fase 1 — Memoria LLM + persistencia (un solo motor).**
- Reemplazar `recent_turns(6)` por historial completo + resumen progresivo en Postgres/SQLite.
- Extracción ADD-only + dedup xxhash + temporalidad (`valid_at`/`invalid_at`).
- Instrumentar desde aquí: log estructurado con `area_id` en cada read/write + métricas de tokens.

**Fase 2 — Vectorial (pgvector, si Fase 1 lo justifica).**
- Tabla `memories(id, text, embedding, entities[], area_ids[], valid_at, invalid_at, created_at, source)`.
- RLS con pertenencias múltiples (`area_ids && current_setting('app.area_ids')`).

**Fase 3 — Grafo (Neo4j Community o CozoDB, según medición).**
- Nodos `(:Persona) (:Proyecto) (:Cliente) (:Decision) (:Tecnología)`; aristas de pertenencia a `(:Area)`.
- Mismo módulo de extracción escribe relaciones Cypher con pertenencias.

**Fase 4 — Unificar + caché.**
- Módulo `memory.py`: `remember(scope, hecho)` / `recall(scope, query)` / `forget(id)`.
- Cache semántica en Valkey (solo pares idempotentes).
- Migrar `state.json` existente; definir cómo cursor-bridge/brazos respetan `area_id`.

**Fase 5 — Orquestación agéntica.**
- LangGraph con jerarquía supervisor→agentes por dominio (revalidar dependencia LangChain).
- Mac Studio como servidor de modelos via Ollama + LiteLLM.

**Fase 6 — Acceso multi-usuario.**
- **IdP/SSO (Keycloak o Authentik)** + mapeo rol→area_ids + TBAC con TTL + auditoría.
- Política de **no-envío-a-nube por defecto** (ver §8).

---

## 8. Riesgos (décimo hombre, ampliado por la revisión)

1. **Fuga de datos a la nube (el más grave):** enviar contexto de negocio a DeepSeek v4 pro rompe el "aislamiento por área" en la práctica. Mitigación: razonamiento primero local (Qwen 122B/gpt-oss-120b); derivar a nube solo tras un gate de complejidad + sanitización (sin PII/identificadores de cliente).
2. **Licencias trampa:** FalkorDB/Memgraph/Redis son source-available (SSPL/BSL/RSAL), no OSI. Descartados.
3. **Proyectos muertos / licencias dinámicas:** Kuzu archivado al ser adquirido; Redis/FalkorDB ya re-licenciaron; Valkey/Neo4j podrían hacerlo. La abstracción `memory.py` mitiga lock-in, pero **falta plan de reemplazo**.
4. **"Más grande ≠ mejor":** pgvector gana a esta escala; un motor dedicado añade ops sin beneficio medido. Subir solo cuando la carga lo demuestre.
5. **LLM local < LLM razón:** el Mac sirve para volumen; el razonamiento duro sigue en nube. No prometer calidad equivalente. Además el **throughput de un solo modelo 70B compartido** es un cuello de botella con varios empleados+agentes concurrentes (sin benchmark propio).
6. **Aislamiento:** solo el motor (RLS/RBAC/namespace) garantiza no-fuga; los prompts no. GateMem lo confirma.
7. **Sobre-ingeniería (autocrítica):** 5 motores para un solo usuario hoy. Riesgo real de abandono por fricción. → arranque incremental con medición.
8. **Drift memoria vs verdad:** ADD-only sin temporalidad acumula hechos obsoletos. Mitigación: temporalidad + invalidación + borrado explícito.
9. **Complejidad operativa y superficie de ataque:** Neo4j (7474/7687), Postgres, Valkey, LiteLLM, Mac = muchos puntos de entrada. Hardening de red (localhost/VPN/TLS/auth) obligatorio.
10. **Contrapresión humana:** empleados pueden rechazar el sistema si el aislamiento rígido les quita contexto legítimo → pertenencias múltiples y roles bien diseñados.

---

## 9. Pendientes / decisiones abiertas (condicionan Fase 1)

- [ ] **IdP/SSO ahora, no en Fase 6:** elegir **Keycloak o Authentik**, mapear rol→area_ids, y diseñar TBAC con TTL como librería reutilizable (cambia cómo se escribe `area_id` desde el día uno).
- [ ] **Pertenencias múltiples vs área única:** adoptar arrays/tabla de unión desde el inicio.
- [ ] **Temporalidad + borrado:** valid_at/invalid_at + invalidación/corrección + "derecho al olvido".
- [ ] **Política de no-envío-a-nube:** gate de complejidad + sanitización antes de DeepSeek.
- [ ] Confirmar modelo exacto de Mac (Studio M4 Max vs M3 Ultra) + benchmark de throughput propio.
- [ ] **Modelo de embedding para español** (nomic vs bge-m3) — decide la calidad de la recuperación.
- [ ] **Separar memoria de agentes vs datos de negocio** (documentos, clientes, deals) — no mezclarlas en un grafo.
- [ ] **Backup/recuperación y versionado de esquema** desde Fase 1 (dump Neo4j/Postgres cron, snapshot SQLite).
- [ ] **Observabilidad:** métricas de token por área, alertas de fuga de aislamiento, costo de nube.
- [ ] Elegir Neo4j Community (servidor) vs CozoDB (embebido) según perfil de operación real.
- [ ] Plan de **migración** de `state.json` y de los brazos (cursor-bridge) respetando `area_id`.

---

## 10. Revisión décimo hombre (LLM independiente) — resumen

La revisión adversaria confirmó las decisiones de base (**licencias OSI**, **aislamiento en el motor**, **ADD-only + híbrido**) y señaló dos sesgos que se **aceptan**:

1. **Sobre-ingeniería prematura:** cinco motores para un volumen de un solo usuario. → Corregido: arranque incremental con un solo motor relacional + medición (§7).
2. **Contradicción interna:** "aislamiento por área" y "cero costo" quedaban comprometidos por dos puntos sin resolver → **fuga a la nube** y **falta de temporalidad/borrado**. → Corregidos (§3, §5, §8).

**Aceptados e incorporados:** pertenencias múltiples de dominio, xxhash en vez de MD5, temporalidad/borrado, IdP con opciones concretas, observabilidad, backup, política de no-envío-a-nube, separación memoria-vs-datos-de-negocio, benchmark empírico del Mac, y precisiones (MLX no universal, embeddings no van con el LLM 70B, sqlite-vec de terceros, regla de ~1-5M vectores como práctica no absoluta).

**Descartados (puntos débiles del revisor):**
- "Incoherencia de fecha": arXiv 2606.18829 = junio 2026, consistente con noviembre 2026. Sin error real.
- "Valkey Bloom como error": es una imprecisión menor de redacción, no una decisión técnica incorrecta.
- "VRAM de la GTX 1060 despreciada": solo importaría si se adopta Qdrant con indexado GPU, que no es el plan a esta escala.

**Veredicto final del revisor:** análisis sólido y bien argumentado en las decisiones de fondo; lo que faltaba era un arranque incremental real y cerrar las tres decisiones abiertas (IdP/SSO, pertenencias múltiples, no-envío-a-nube) **antes** de pasar a Fase 1. Incorporado.
