# Arquitectura de la memoria de Johnny

Informe del sistema que está en el código de este repositorio
(`scripts/memoria.py`, `scripts/conversacion.py`, `scripts/schema_*.sql`)
y de cómo lo consume la voz (`johnny-orb`). Fecha de corte: 2026-11-26.

La memoria no es una base vectorial aparte más un grafo aparte más un OLTP aparte.
Es **un solo Postgres** (base `irene`, esquema `memoria`) que hace las tres cosas,
más una caché Valkey que se puede tirar y reconstruir, más dos SQLite que **no**
guardan la conversación: guardan la gobernanza de la documentación.

Qdrant existió (ADR-0008). ADR-0012 lo retiró. El `docker-compose` de
`qdrant/` sigue en el repo como resto histórico. El contenedor no es el índice
que consulta `memoria.py`.

---

## 1. Las piezas y el papel de cada una

| Pieza | Motor real | Qué guarda | ¿Es la verdad? |
|---|---|---|---|
| OLTP | Postgres  (base `irene`, esquema `memoria`) | identidades, entidades, aristas, chunks, mensajes, bindings, core memory, caché semántica | Sí. Una transacción o entra completa o no entra. |
| Índice vectorial | extensión **pgvector** dentro de ese mismo Postgres | columna `embedding vector(384)` + índice HNSW coseno | No es otro servidor. Es una columna de la fila OLTP. |
| Grafo | tablas `memoria.entidades` + `memoria.aristas` en ese mismo Postgres | nodos con texto y aristas con tipo y vigencia | El esquema sí. El recorrido multi-salto y el llenado de aristas en producción, no. |
| Caché caliente | Valkey (imagen `valkey/valkey:8`, loopback `127.0.0.1:6380`) | últimos 50 mensajes de un hilo, 24 h | No. Si se borra, la lectura cae a Postgres. |
| Caché semántica | tabla `memoria.cache_semantica` (pgvector) | pregunta parecida → respuesta ya dada | Derivada. Umbral 0.95. |
| Gobernanza | SQLite `state.db` | solicitudes, requisitos, ADR, prosa de docs | Verdad de la **documentación de ingeniería**, no de la charla. |
| Auditoría | SQLite `trace.db` | eventos append-only con hash encadenado | Verdad de **quién tocó la documentación**, no de la memoria. |
| Embeddings | fastembed, modelo `paraphrase-multilingual-MiniLM-L12-v2` | un vector de 384 floats por texto, en local, sin API de pago | Se calcula en el proceso Python y se guarda en Postgres. |
| Identidad | rol de Postgres `memoria_<sub>` + tabla `memoria.identidades` | qué áreas y qué proyecto puede ver esa persona | El cliente no elige la identidad en el SQL. La elige la contraseña con la que conecta. |

ADR que fijan esto: 0011 (grafo en Postgres), 0012 (un solo motor, Qdrant fuera),
0013 (Valkey + caché semántica), 0014 (Postgres verdad, Valkey derivada),
0015 (tiempo, resumen, hechos, core memory), 0016 (Telegram por grupo y tema).

---

## 2. Cómo se unen

```
                         texto del usuario
                                │
                                ▼
                    fastembed  (384 dims, local)
                                │
            ┌───────────────────┼────────────────────┐
            ▼                   ▼                    ▼
     memoria.buscar      add_turn_mensaje      cache_lookup
     (entidades)         (mensajes)            (cache_semantica)
            │                   │                    │
            └──────── Postgres irene / esquema memoria ────────┘
                                │  transacción ACID
                                │  RLS: el rol no lee tablas a pelo
                                ▼
                     Valkey  RPUSH + LTRIM 50 + EXPIRE 24h
                     (solo el camino de conversación;
                      si falla, el mensaje ya está en Postgres)

Ingesta de documentación (otro camino, batch):

     state.db (SQLite) ──ingest()──► entidades + chunks
     (borra y recarga esas tres tablas; no toca mensajes)
```

Regla de unión: **primero Postgres, después Valkey**. Valkey nunca es la
fuente. Si Valkey miente (entrada sin HMAC válido), `read()` tira la lista
entera y lee Postgres.

La voz no habla SQL. `johnny-orb` llama por subproceso:

```
python memoria.py search "<texto>" --sub yony
```

Eso solo busca **entidades** (hechos y docs ingeridos), no el historial de
chat. El historial de voz se escribe por otro comando,
`conversacion.py add-turn-voice`.

---

## 3. Postgres como OLTP

OLTP aquí quiere decir: filas con claves, claves foráneas, una transacción
por turno, y aislamiento por rol. No hay un segundo producto llamado “OLTP”.

Conexión de administración: variable `MEMORIA_ADMIN_DATABASE_URL`, por defecto
`127.0.0.1:5432`, base `irene`. Conexión de una persona: rol
`memoria_yony`, `memoria_emp_mkt` o `memoria_emp_irene`, cada uno con su
contraseña en `scripts/role_passwords.json` (ese archivo no se sube a git).

`init` hace, en este orden:

1. Crea el esquema `memoria` si no existe.
2. Crea un `ROLE ... LOGIN ... NOBYPASSRLS` por persona de `control_access.json`.
3. Aplica `schema_memoria.sql` y `schema_semantic_cache.sql`.
4. Da `GRANT EXECUTE` solo sobre las funciones. No da `SELECT` suelto sobre las tablas.

Personas que crea el archivo de control si no existe:

| sub | rol de BD | alcance |
|---|---|---|
| `yony` | `memoria_yony` | root (`es_root = true`): ve todo |
| `emp-mkt` | `memoria_emp_mkt` | proyecto `johnny-engineering`, áreas `marketing` y `docs` |
| `emp-irene` | `memoria_emp_irene` | proyecto `irene`, áreas `negocio`, `facturacion`, `requisitos` |

### Ejemplo: un turno que entra o no entra

Yony dice por voz “mañana reviso el presupuesto” y el asistente responde
“quedo anotado”. `add_turn_voice` llama a `memoria.add_turn_mensaje` **una vez**.
Dentro de la función:

1. Mira `session_user`. Si el rol no está en `identidades`, lanza excepción y no escribe nada.
2. Si no es root, exige que el área y el proyecto estén en su fila. Si no, excepción y no escribe nada.
3. `INSERT` de la conversación con `ON CONFLICT DO NOTHING` sobre
   `(chat_id, project_id, area_id, thread_id)`.
4. `INSERT` del mensaje `user` y del mensaje `assistant`, los dos en la misma función.

Si el segundo `INSERT` falla, Postgres revierte los dos. No queda un turno
a medias. Después, y solo después, Python hace `RPUSH` a Valkey. Si Valkey
está caído, el print es un aviso y el turno sigue en Postgres.

Datos fijos del canal de voz:

- `chat_id = 0` (no es Telegram)
- `project_id = johnny`
- `area_id = voz-johnny-orb`
- `thread_id = voz`
- `canal = voz`

Clave Valkey resultante: `conv:0:johnny:voz-johnny-orb:voz`.

---

## 4. La columna vectorial (pgvector)

No hay un servidor de vectores. Cada fila que se quiere buscar por significado
lleva una columna `embedding vector(384)`.

El modelo es multilingüe y corre en la máquina (ONNX vía fastembed, sin torch
en este camino). Un texto entra, salen 384 números. Esos números se guardan
en la misma transacción que el texto.

Índice, en entidades, chunks, mensajes y caché semántica:

```sql
USING hnsw (embedding vector_cosine_ops)
```

La distancia que usa Postgres es `embedding <=> consulta`. El score que
devolvemos es `1 - distancia`. 1 es idéntico. 0 es ortogonal.

`memoria.buscar(vector, límite)` hace esto:

1. `SELECT` de `identidades` donde `db_role = session_user`.
2. Si no hay fila, devuelve cero filas (cerrado).
3. Si `es_root`, ordena todas las entidades vigentes por distancia y corta a N.
4. Si no es root, antes filtra `project_id` igual al suyo **y**
   `area_ids && area_ids` (intersección de arrays de Postgres).
5. Una entidad con `invalid_at` en el pasado no sale.

### Ejemplo: la misma frase, dos personas

Hay una entidad `REQ-MEM-02`, proyecto `johnny-engineering`, áreas
`{requisitos, mem}`, texto “el hecho se puede retractar con invalid_at”.

- `memoria.py search "retractar un hecho" --sub yony`
  conecta como `memoria_yony`. Es root. La función devuelve `REQ-MEM-02`
  con un score alto, junto con otros vecinos.
- La misma frase `--sub emp-irene` conecta como `memoria_emp_irene`,
  proyecto `irene`. El `WHERE` de proyecto no coincide. La fila no sale,
  aunque el vector sea casi igual.
- `--sub emp-mkt` sí puede verla: su proyecto es `johnny-engineering` y
  sus áreas se cruzan con `docs`… espera: las áreas de la entidad son
  `requisitos` y `mem`, y las de emp-mkt son `marketing` y `docs`.
  La intersección está vacía, así que **tampoco** la ve. El filtro es
  proyecto **y** área, los dos.

Eso es el aislamiento. No es un `if` en Python después de traer las filas.
La función corre como dueño (`SECURITY DEFINER`) y el `WHERE` ya recortó.

Lo que la búsqueda **no** devuelve: el texto del chunk. Devuelve
`ref, project_id, area_ids, tipo, estado, score`. Quien llama (la voz)
ve el identificador y el score, no el párrafo.

Los chunks se escriben en `ingest()` con el mismo vector, pero
`memoria.buscar` no lee `memoria.chunks`. Hoy el índice de chunks no
participa en la búsqueda.

---

## 5. El grafo

Un nodo es una fila de `memoria.entidades`: `ref` único, `tipo`, proyecto,
áreas, estado, contenido, vector, `valid_at`, `invalid_at`.

Una arista es una fila de `memoria.aristas`:

- `origen_id` y `destino_id` apuntan a `entidades.id` (si se borra el nodo, cascada).
- `tipo_rel` es el nombre de la relación (`decide`, `menciona`, `contradice`…).
- `metadata` es JSON.
- `valid_at` / `invalid_at` hacen el grafo temporal: la relación puede dejar de valer sin borrarse.

No hay Neo4j, FalkorDB ni Memgraph. ADR-0011 los descartó: los motores de grafo
con control de acceso fino son de pago, y los libres o no tienen roles o
cambian de licencia. El recorrido de varios saltos, cuando exista, será un
`WITH RECURSIVE` de SQL.

### Qué hace hoy el grafo y qué no

`ingest()` hace `TRUNCATE` de entidades, chunks, aristas e identidades, y
vuelve a insertar nodos desde `state.db`. **No inserta ninguna arista.**
El único `INSERT INTO memoria.aristas` del repositorio está en un test.

`invalidar(ref)` sí mantiene el grafo coherente: pone `invalid_at = now()`
en la entidad, en sus chunks y en toda arista que toque ese nodo.

No hay función `vecinos(ref)` ni `camino(a, b)`. Preguntar “qué ADR decide
este requisito” por el grafo no tiene recorrido implementado. Esa relación,
en la documentación, vive en SQLite (`requisito_adr`), no como arista de memoria.

### Ejemplo: retractar un hecho y lo que le pasa a la arista

Supón que un test (o un futuro escritor) creó:

- nodo `hecho-casa`, contenido “el usuario vive en Lima”
- nodo `hecho-ciudad`, contenido “Lima”
- arista `hecho-casa --vive_en--> hecho-ciudad`

Alguien con scope llama `memoria.py invalidar hecho-casa --sub yony`.

1. La función comprueba el rol.
2. `UPDATE entidades SET invalid_at = now() WHERE ref = 'hecho-casa'`.
3. El mismo sello en `chunks` de ese ref.
4. El mismo sello en aristas cuyo origen o destino sea ese id.

`buscar("dónde vive")` ya no devuelve `hecho-casa`, porque el `WHERE`
exige `invalid_at IS NULL OR invalid_at > now()`. La fila sigue en disco
para auditoría. No se hace `DELETE`.

---

## 6. Valkey, la caché caliente

Compose: `valkey/docker-compose.yml`.

- Escucha solo en `127.0.0.1:6380` (el 6379 lo usa otro Redis del entorno).
- Contraseña por `VALKEY_PASSWORD` (archivo `valkey/.env`, no va a git).
- Tope 512 MB, política `allkeys-lru`.
- Sin AOF: si el proceso muere, la lista se pierde. Es a propósito.

Patrón cache-aside + write-through, no dos verdades:

**Escritura** (`add`, `add_turn_telegram`, `add_turn_voice`):

1. `INSERT` en Postgres (si esto falla, no se toca Valkey).
2. `RPUSH conv:{chat}:{proyecto}:{área}:{hilo}` con JSON
   `{rol, contenido, ts, mac}`.
3. `LTRIM` para dejar solo los últimos 50.
4. `EXPIRE` 86400 segundos (`WORKING_TTL`).

**Lectura** (`read`):

1. Resuelve área y proyecto de la identidad antes de abrir Valkey.
2. `LRANGE` de la lista.
3. Cada elemento se verifica con HMAC-SHA256. La firma es
   `HMAC(clave, rol|contenido|ts)`. La clave es la misma contraseña de Valkey.
4. Si **una** entrada no valida, se tira la lista completa y se lee Postgres.
5. Si Valkey no responde, también se lee Postgres.
6. Se imprimen los últimos 10.

La lectura de Postgres **no** vuelve a llenar Valkey. El ADR lo deja como
opcional y el código no lo hace. El siguiente `add` sí reconstruye la cola
desde los mensajes nuevos, no desde el historial viejo.

### Ejemplo: Telegram, dos grupos, el mismo tema “General”

En Telegram el tema General suele ser `thread_id = 1` en todos los grupos.
Sin `chat_id` en la clave, los dos grupos compartirían memoria.

Grupo A `chat_id=111`, tema 1. Grupo B `chat_id=222`, tema 1.

1. Llega el primer mensaje del grupo A. `ensure_topic_binding` no encuentra fila.
2. Inserta con `bind_topic_if_absent`: `project_id=telegram`,
   `area_id=tg-111-1`. `ON CONFLICT DO NOTHING`: si dos mensajes llegan
   juntos, el primero gana el área y el segundo no la pisa.
3. `add_turn_mensaje` escribe en la conversación
   `(111, telegram, tg-111-1, "1")`.
4. Valkey: `conv:111:telegram:tg-111-1:1`.
5. El grupo B cae en `tg-222-1` y en otra clave. No se mezclan.

Si el binding está `enabled=false`, `ensure_topic_binding` lanza error y
no guarda el mensaje.

---

## 7. Caché semántica

Tabla `memoria.cache_semantica`: área, proyecto, hash corto del prompt,
texto de la pregunta, respuesta, vector, `hit_count`.

Único por `(area_id, project_id, prompt_hash)`.

`cache_lookup` (umbral por defecto 0.95):

1. Identidad por `session_user`. Sin identidad, cero filas.
2. No-root: solo filas de su proyecto y de un área suya.
3. Se queda con la más cercana que supere el umbral. Si hay empate de
   distancia, gana la más nueva (`ts DESC`).
4. Suma 1 a `hit_count` y devuelve la respuesta.

`cache_guardar` rechaza escribir en un área que el rol no tiene. Un
empleado no puede dejar una respuesta envenenada en el área de otro.

### Ejemplo

1. Alguien de marketing pregunta “¿cuál es el tono de la campaña?”.
2. El modelo responde “cercano, sin tecnicismos”.
3. `cache_store(..., area_id=marketing, project_id=johnny-engineering)`
   guarda pregunta, respuesta y vector. Hash = primeros 16 hex de SHA-256 del texto.
4. Una hora después llega “qué tono usamos en la campaña”.
   El coseno da 0.97. No se llama al modelo: se devuelve la respuesta guardada
   y `hit_count` pasa a 1.
5. La misma frase desde `emp-irene` no ve esa fila: otro proyecto.
6. Si el texto es distinto de verdad (“¿cuál es el precio?”) y el coseno
   queda en 0.40, la función no devuelve nada y hay que llamar al modelo.

Esta tabla no la consulta el turno de voz ni el de Telegram. Esas rutas
escriben mensajes y no pasan por `cache_lookup`. La función está lista;
el cable hasta el modelo de cada canal no.

---

## 8. SQLite: qué hace en este sistema y qué no

Hay dos archivos, los dos fuera de git.

### `state.db` — de dónde sale el conocimiento de ingeniería

Tablas: `solicitudes`, `requisitos`, `adrs`, `documentos`, relaciones
`requisito_adr` / `requisito_diseno` / `requisito_test`.

`memoria.py ingest` lee solo cuatro consultas:

| Tabla SQLite | Qué se vuelve en Postgres |
|---|---|
| `solicitudes` | entidad `tipo=solicitud`, área `solicitudes`, texto “Solicitud SOL-00N: …” |
| `requisitos` | entidad `tipo=requisito`, áreas `requisitos` + dominio en minúscula |
| `adrs` | entidad `tipo=adr`, áreas `adr` y `decisiones`, texto solo id + título (no el cuerpo) |
| `documentos` | entidad `tipo=documento`, área = tipo, texto recortado a 800 caracteres |

Cada fila se duplica en `chunks` con el mismo vector. Luego `ingest` hace
`TRUNCATE` de entidades, chunks, aristas e identidades y las vuelve a crear.
No toca `mensajes`, `conversaciones`, `cache_semantica` ni `core_memory`.

Si se corre `ingest` en caliente, se pierden los hechos extraídos de las
charlas (viven en `entidades`) y se pierden las aristas. Las conversaciones
siguen.

### `trace.db` — bitácora de la documentación

Tabla `events`. Cada fila lleva el hash de la anterior. Sirve para el agente
de docs y para `cli.py` cuando cambia un requisito. No registra
`memoria.buscar` ni los turnos de voz.

### Ejemplo del camino docs → búsqueda

1. En SQLite existe `REQ-SEC-01`, dominio `SEC`, descripción “el acceso es por rol”.
2. `python3 scripts/memoria.py ingest --admin` embebe esa frase y crea la entidad `REQ-SEC-01`.
3. `python3 scripts/memoria.py search "acceso por rol" --sub yony` la devuelve si el coseno la pone entre las 5 primeras.
4. `emp-irene` no la recibe: proyecto distinto.

---

## 9. Casos, paso a paso

### Caso A — Yony habla por el orbe

1. El orbe tiene el texto del usuario y la respuesta del modelo.
2. Para **recordar después**, llama `conversacion.py add-turn-voice`.
3. fastembed calcula dos vectores (usuario y asistente).
4. `add_turn_mensaje(0, 'voz-johnny-orb', 'johnny', 'voz', 'voz', ...)` escribe las dos filas.
5. Valkey recibe las dos entradas firmadas en `conv:0:johnny:voz-johnny-orb:voz`.
6. Para **consultar** en el turno siguiente, el orbe llama `memoria.py search`.
   Eso mira `entidades`, no `mensajes`. El turno de voz no aparece en esa búsqueda
   hasta que alguien lo promueva a hecho con `extraer_hechos`.
7. Si la búsqueda tarda más del timeout del orbe (1,5 s) o el script falla,
   el orbe sigue con lista vacía. No bloquea la frase.

### Caso B — Un tema de Telegram

1. Mensaje en el chat `9001`, tema `7`, nombre “Ventas”.
2. `add-turn-telegram` resuelve el binding. Si no existe, área `tg-9001-7`, proyecto `telegram`.
3. Un solo `add_turn_mensaje` guarda user + assistant.
4. Valkey: `conv:9001:telegram:tg-9001-7:7`, recorte a 50, TTL 24 h.
5. `read` de ese hilo, si Valkey vive y los HMAC cuadran, imprime desde Valkey.
6. Si alguien edita a mano un JSON de la lista y rompe el HMAC, `read` ignora Valkey y lee las filas de `mensajes`.

### Caso C — Sacar un hecho durable de la charla

`extraer_hechos` lee la conversación en Postgres y llama a un extractor.
El extractor por defecto es una lista vacía: **no hay modelo enganchado**.
Hay que pasar una función que devuelva `{ref, contenido, tipo}`.

Con un extractor que devuelve
`{ref: "hecho-ciudad", contenido: "el usuario vive en Lima", tipo: "hecho"}`:

1. Se embebe “el usuario vive en Lima”.
2. `buscar(..., 1)` trae el vecino más cercano.
3. Si ese score es ≥ 0.95, se guarda su `ref` en `conflicto_con`. No se borra el vecino.
4. `agregar_hecho` inserta la entidad. Si el `ref` ya existe en otro proyecto, la función aborta.
5. A partir de aquí `search` sí puede devolver `hecho-ciudad`, porque ya es entidad.

El umbral es solo coseno. “Reside en la capital peruana” puede no chocar
con “vive en Lima” si el modelo de 384 dims no los acerca a 0.95.

### Caso D — Fusionar duplicados

Dos hechos vigentes, mismo tipo, mismo texto, coseno ≥ 0.97.

`memoria.consolidar(0.97)`:

1. Toma un advisory lock para que dos consolidaciones no corran a la vez.
2. Si los textos son **iguales**, pone `invalid_at` en el origen. No copia el texto (sería duplicarlo).
3. Si los textos son **parecidos pero no iguales**, no fusiona: escribe `conflicto_con`. Así no se mezcla “vive en Lima” con “vive en Cusco” solo porque el vector se parece.

`fusionar(origen, destino)` es el camino manual: concatena el texto del origen al destino, invalida el origen, y exige que los dos refs estén en el scope. También lleva lock e ignora un segundo intento si el origen ya estaba invalidado.

### Caso E — Core memory

Bloques editables por identidad, tabla `core_memory`, único `(sub, bloque)`.

- `core_replace(sub, "persona", "Yony, habla español, prefiere respuestas cortas")` deja ese texto.
- `core_append(sub, "persona", "No usar jerga de ventas")` le suma una línea.

El `sub` sale de `session_user`, no de un parámetro. Un rol no escribe el bloque de otro.
Nada en el turno de voz lee estos bloques para pegarlos al prompt. Están persistidos y sin consumidor en el orbe.

### Caso F — Resumen de una conversación larga

`consolidar` de `conversacion.py` (no confundir con `memoria.consolidar` de entidades):

1. Lee hasta 1000 mensajes del hilo.
2. Si hay 20 o menos, no hace nada.
3. Toma todos menos los 20 últimos. Anota el `ts` del último de ese tramo **antes** de llamar al modelo.
4. Pide un resumen (DeepSeek, o una función inyectada en tests).
5. `set_resumen` guarda el texto en `conversaciones.resumen` y marca `consolidado=true` solo en mensajes con `ts <=` ese corte.
6. Un mensaje que entró mientras el modelo resumía queda sin marcar.

---

## 10. Beneficios de haberlo dejado así

- **Una transacción.** El texto, el vector y el permiso viven en la misma fila y en el mismo commit. No hay un trabajo que “sincronice Qdrant con Postgres”.
- **Un backup.** Copiar la base `irene` se lleva grafo, vectores, chat y caché semántica.
- **El permiso no lo declara el cliente.** Pasar `--sub emp-mkt` solo elige qué contraseña usa el proceso. Dentro de SQL la identidad es `session_user`. No hay un parámetro `soy_root=true`.
- **Cerrado por defecto.** Rol desconocido: la búsqueda devuelve vacío y la escritura lanza error. Tema de Telegram deshabilitado: no se persiste.
- **Valkey puede desaparecer.** El chat sigue leyéndose. La lista caliente es un atajo de los últimos 50, 24 horas, con firma por entrada.
- **El tiempo no borra.** Invalidar sella la fila. Se puede saber qué se creyó y cuándo dejó de valer.
- **Los canales no se pisan.** Voz es un área. Cada tema de Telegram es otra. La clave lleva chat, proyecto, área e hilo.
- **Embeddings en la casa.** El texto de la memoria no sale a un API de embeddings. El modelo cabe en CPU.
- **La documentación de ingeniería entra al mismo índice** con `ingest`, así una pregunta puede caer en un requisito o un ADR sin un buscador distinto.

---

## 11. Lo que falta para que funcione mejor

Ordenado por lo que más cambia el uso real.

1. **La búsqueda no lee la conversación.** `buscar` solo mira `entidades`. Un turno de voz o de Telegram no se recupera por significado hasta que un extractor lo convierta en hecho. El extractor por defecto no llama a ningún modelo. Falta un job que, al cerrar el turno, saque hechos y los inserte con `agregar_hecho`.
2. **La búsqueda no devuelve el texto.** El orbe recibe `ref` y `score`. Para contestar con la memoria hay que volver a leer el contenido, y hoy el comando `search` no lo imprime. Hace falta devolver `contenido` (recortado) dentro del scope.
3. **Los chunks no se consultan.** Se escriben y se indexan, y `buscar` no los toca. O se buscan, o se dejan de escribir para no mantener un índice muerto.
4. **El grafo no tiene aristas de producción ni recorrido.** El esquema temporal está. `ingest` las borra y no las crea. Falta decidir las relaciones (requisito→ADR, hecho→hecho) y una función `vecinos(ref, profundidad)` con tope de saltos, también filtrada por identidad.
5. **La caché semántica no está en el camino del modelo.** `cache_lookup` / `cache_guardar` existen y aíslan por área. Ni la voz ni Telegram los llaman, así que no ahorran tokens.
6. **Core memory no entra al prompt.** Los bloques se guardan y nadie los lee al armar el mensaje del modelo.
7. **`ingest` es destructivo con los hechos.** `TRUNCATE` de entidades se lleva también lo extraído de las charlas. Tiene que ser un upsert de las filas que vienen de `state.db`, sin tocar `estado='hecho'`.
8. **El cuerpo del ADR no se embebe.** `ingest` guarda “ADR 0012: título”, no la decisión. Una pregunta por el contenido del ADR no tiene de dónde agarrarse, salvo el recorte de 800 caracteres de `documentos`.
9. **Conflicto solo por coseno 0.95.** Una paráfrasis no marca `conflicto_con`. Falta comparar sujeto y valor (“ciudad = Lima” contra “ciudad = Cusco”), no solo el vector.
10. **Valkey no se rellena en el miss.** Tras un reinicio, `read` va a Postgres y no hace `RPUSH` del resultado. La siguiente lectura vuelve a pagar Postgres hasta que haya un `add`.
11. **HMAC no cubre a quien ya tiene la máquina.** La clave de la firma es la contraseña de Valkey, leída por el mismo proceso. Sirve contra una escritura ciega en la lista. No sirve contra quien lee el código y `valkey/.env`.
12. **`pg_hba` en trust dentro del contenedor.** Desde `docker exec`, un rol local entra sin la contraseña del archivo. Fuera, SCRAM sí pide clave. Sigue pendiente a propósito. Mientras tanto, el modelo “una contraseña por rol” no se cumple dentro del contenedor.
13. **Identidad de verdad (Authentik) no está.** Fase 2: un IdP, no un JSON de tres personas. Los canales (Telegram, voz, WhatsApp) no tienen pairing con OTP.
14. **Búsqueda híbrida.** pgvector no trae BM25. Un código `REQ-SEC-01` se encuentra mal si el vector no lo acerca. ParadeDB, o un `tsvector` al lado del HNSW, cubre el caso léxico. Qdrant solo volvería a justificarse por encima de 1–5 millones de vectores o con filtro muy selectivo.
15. **La imagen de Valkey es la 8 y el ADR dice 9.** El compose fija `valkey/valkey:8`. Hay que alinear tag y documento, o dejar escrito que 8 es lo que corre.
16. **El backlog aún marca “desplegar Valkey” como no hecho** en un ítem, y el compose ya existe. Conviene comprobar que el contenedor está arriba y cerrar ese ítem, o el informe y el backlog se contradicen.
17. **Auditoría de consultas.** `trace.db` no anota quién buscó qué. Para varios usuarios hace falta un evento por `buscar` (sub, área, ref devueltos), sin guardar el texto completo si es privado.
18. **El orbe y esta base no comparten el área de voz en la búsqueda.** La voz escribe en proyecto `johnny` / área `voz-johnny-orb`. `yony` es root y por eso la vería si fuera una entidad. Un empleado no. Y como el turno no es entidad, ni el root lo encuentra con `search`.

---

## 12. Dónde está cada cosa

| Qué | Archivo |
|---|---|
| Esquema grafo + vector + funciones de hechos | `scripts/schema_memoria.sql` |
| Esquema de chat, bindings, turno atómico | `scripts/schema_conversacion.sql` |
| Caché semántica | `scripts/schema_semantic_cache.sql` |
| Init, ingest, search, invalidar, fusionar | `scripts/memoria.py` |
| Chat, Valkey, HMAC, voz, Telegram | `scripts/conversacion.py` |
| Valkey | `valkey/docker-compose.yml` |
| Resto de Qdrant (no es el índice activo) | `qdrant/docker-compose.yml` |
| Decisiones | `docs/adr/0011` … `0016` |
| Huecos ya anotados | `docs/08-pendientes/backlog.md` |
| Cliente de la voz | `johnny-orb` `memory_client.retrieve` → `memoria.py search` |
