-- schema_conversacion.sql — historial de conversación (ADR-0014 + ADR-0016 Telegram multi-tema)
-- Postgres = ÚNICA fuente de verdad (dato + embeddings). Valkey = caché derivada (hot-path).
-- RLS FORCE por area_id + funciones SECURITY DEFINER (patrón ADR-0012).
--
-- ADR-0016: aislamiento por chat_id para Telegram multi-grupo/tema. La clave de conversación
-- es (chat_id, project_id, area_id, thread_id): dos grupos con el mismo thread_id (p.ej. ambos
-- tienen "General"=1) NO colisionan, y un tema jamás se mezcla con otro área/proyecto.

CREATE TABLE IF NOT EXISTS memoria.conversaciones (
    id          BIGSERIAL PRIMARY KEY,
    chat_id     BIGINT NOT NULL DEFAULT 0,   -- 0 = no-Telegram (CLI/local); id de chat Telegram si aplica
    area_id     TEXT NOT NULL,               -- scope de aislamiento (rol/área)
    project_id  TEXT NOT NULL,
    canal       TEXT NOT NULL DEFAULT 'telegram',   -- telegram | whatsapp | app | cli
    thread_id   TEXT NOT NULL,               -- continuidad multi-turno
    resumen     TEXT,                        -- consolidación (summarización) de mensajes viejos
    resumen_at  TIMESTAMPTZ,                 -- cuándo se consolidó por última vez
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Migración ADR-0016 (idempotente): añadir chat_id a tablas pre-existentes y retirar el UNIQUE viejo.
ALTER TABLE memoria.conversaciones ADD COLUMN IF NOT EXISTS chat_id BIGINT NOT NULL DEFAULT 0;
ALTER TABLE memoria.conversaciones DROP CONSTRAINT IF EXISTS uq_conv_area_thread;

CREATE INDEX IF NOT EXISTS idx_conv_chat_area_thread
    ON memoria.conversaciones (chat_id, area_id, thread_id, created_at);

CREATE TABLE IF NOT EXISTS memoria.mensajes (
    id               BIGSERIAL PRIMARY KEY,
    conversacion_id  BIGINT NOT NULL REFERENCES memoria.conversaciones(id) ON DELETE CASCADE,
    rol              TEXT NOT NULL,      -- user | assistant | system | tool
    contenido        TEXT NOT NULL,
    embedding        vector(384),        -- para RAG-memoria semántica sobre conversaciones
    consolidado      BOOLEAN NOT NULL DEFAULT false,  -- true = ya resumido en conversaciones.resumen
    ts               TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_msgs_conv_ts ON memoria.mensajes (conversacion_id, ts);
CREATE INDEX IF NOT EXISTS idx_msgs_emb ON memoria.mensajes USING hnsw (embedding vector_cosine_ops);

-- ─────────────────────────────────────────────────────────────────────────────
-- Bindings de topics de Telegram → scope de memoria (ADR-0016).
-- Fuente de verdad RUNTIME del mapeo (no constante de Python, no config): transaccional
-- junto al write y con constraints. Clave = (chat_id, thread_id): no hay colisión entre grupos.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS memoria.telegram_topic_bindings (
    chat_id     BIGINT NOT NULL,
    thread_id   BIGINT NOT NULL,
    project_id  TEXT NOT NULL,
    area_id     TEXT NOT NULL,
    topic_name  TEXT,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (chat_id, thread_id)
);
-- Un topic = un scope ÚNICO: dos topics no pueden compartir (project_id, area_id) y mezclar
-- memoria durable (cierra la colisión de slug entre nombres distintos).
ALTER TABLE memoria.telegram_topic_bindings DROP CONSTRAINT IF EXISTS uq_topic_bind_scope;
ALTER TABLE memoria.telegram_topic_bindings ADD CONSTRAINT uq_topic_bind_scope UNIQUE (project_id, area_id);

-- Limpiar firmas obsoletas (ADR-0016 amplía la clave a chat_id; sin esto quedarían overloads viejos).
DROP FUNCTION IF EXISTS memoria.leer_conversacion(TEXT, INT);
DROP FUNCTION IF EXISTS memoria.add_mensaje(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, vector);
DROP FUNCTION IF EXISTS memoria.set_resumen(TEXT, TEXT, TIMESTAMPTZ, TEXT, TEXT);

-- Función SECURITY DEFINER: leer la conversación de una identidad con scope aplicado interno.
-- Filtra por (chat_id, project_id, area_id, thread_id) EXACTO (no por thread_id pelado): cierra
-- la mezcla cross-área/proyecto que ocurría cuando dos scopes compartían el mismo thread_id.
CREATE OR REPLACE FUNCTION memoria.leer_conversacion(
    p_chat_id    BIGINT,
    p_project_id TEXT,
    p_area_id    TEXT,
    p_thread_id  TEXT,
    p_limit      INT DEFAULT 50
)
RETURNS TABLE(rol TEXT, contenido TEXT, ts TIMESTAMPTZ, canal TEXT, area_id TEXT)
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RETURN;  -- fail-closed
    END IF;
    IF NOT r.es_root THEN
        IF NOT (p_area_id = ANY(r.area_ids)) OR p_project_id <> r.project_id THEN
            RETURN;  -- fail-closed: fuera del scope de esta identidad
        END IF;
    END IF;
    RETURN QUERY
        SELECT * FROM (
            SELECT m.rol, m.contenido, m.ts, c.canal, c.area_id
            FROM memoria.mensajes m
            JOIN memoria.conversaciones c ON c.id = m.conversacion_id
            WHERE c.chat_id = p_chat_id
              AND c.project_id = p_project_id
              AND c.area_id = p_area_id
              AND c.thread_id = p_thread_id
            ORDER BY m.ts DESC
            LIMIT p_limit
        ) sub ORDER BY ts ASC;
END;
$$;

-- RLS: negar acceso directo a tablas (solo las funciones SECURITY DEFINER, dueñas).
ALTER TABLE memoria.conversaciones ENABLE ROW LEVEL SECURITY;
ALTER TABLE memoria.mensajes      ENABLE ROW LEVEL SECURITY;
ALTER TABLE memoria.telegram_topic_bindings ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS solo_dueño_convs ON memoria.conversaciones;
DROP POLICY IF EXISTS solo_dueño_msgs  ON memoria.mensajes;
DROP POLICY IF EXISTS solo_dueño_binds ON memoria.telegram_topic_bindings;
CREATE POLICY solo_dueño_convs   ON memoria.conversaciones          USING (current_user = 'postgres');
CREATE POLICY solo_dueño_msgs    ON memoria.mensajes                USING (current_user = 'postgres');
CREATE POLICY solo_dueño_binds   ON memoria.telegram_topic_bindings USING (current_user = 'postgres');
ALTER TABLE memoria.conversaciones          FORCE ROW LEVEL SECURITY;
ALTER TABLE memoria.mensajes                FORCE ROW LEVEL SECURITY;
ALTER TABLE memoria.telegram_topic_bindings FORCE ROW LEVEL SECURITY;

-- UNIQUE para upsert atómico (cierra el race de conversaciones duplicadas).
-- Clave completa (chat_id, project_id, area_id, thread_id): dos grupos con el mismo thread_id,
-- o dos proyectos con el mismo area+thread, NO se mezclan.
ALTER TABLE memoria.conversaciones DROP CONSTRAINT IF EXISTS uq_conv_chat_area_thread;
ALTER TABLE memoria.conversaciones
    ADD CONSTRAINT uq_conv_chat_area_thread UNIQUE (chat_id, project_id, area_id, thread_id);

-- Escritura SECURITY DEFINER: valida el área/proyecto contra session_user y escribe atómico.
CREATE OR REPLACE FUNCTION memoria.add_mensaje(
    p_chat_id    BIGINT,
    p_area_id    TEXT, p_project_id TEXT, p_thread_id TEXT,
    p_canal      TEXT, p_rol TEXT, p_contenido TEXT, p_emb vector
)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
    cid BIGINT;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'identidad no mapeada (fail-closed)';
    END IF;
    IF NOT r.es_root THEN
        IF NOT (p_area_id = ANY(r.area_ids)) OR p_project_id <> r.project_id THEN
            RAISE EXCEPTION 'área/proyecto no autorizado para esta identidad';
        END IF;
    END IF;
    INSERT INTO memoria.conversaciones (chat_id, area_id, project_id, canal, thread_id)
    VALUES (p_chat_id, p_area_id, p_project_id, p_canal, p_thread_id)
    ON CONFLICT (chat_id, project_id, area_id, thread_id) DO NOTHING;
    SELECT id INTO cid FROM memoria.conversaciones
    WHERE chat_id = p_chat_id AND project_id = p_project_id
      AND area_id = p_area_id AND thread_id = p_thread_id;
    INSERT INTO memoria.mensajes (conversacion_id, rol, contenido, embedding)
    VALUES (cid, p_rol, p_contenido, p_emb);
END;
$$;

-- Turno ATÓMICO (ADR-0016): persiste user + assistant en UNA sola transacción. Si falla el
-- segundo write, se revierte TODO (sin turnos parciales ni duplicados en retry).
CREATE OR REPLACE FUNCTION memoria.add_turn_mensaje(
    p_chat_id    BIGINT,
    p_area_id    TEXT, p_project_id TEXT, p_thread_id TEXT, p_canal TEXT,
    p_user_contenido TEXT, p_user_emb vector,
    p_asst_contenido TEXT, p_asst_emb vector
)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
    cid BIGINT;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'identidad no mapeada (fail-closed)';
    END IF;
    IF NOT r.es_root THEN
        IF NOT (p_area_id = ANY(r.area_ids)) OR p_project_id <> r.project_id THEN
            RAISE EXCEPTION 'área/proyecto no autorizado para esta identidad';
        END IF;
    END IF;
    INSERT INTO memoria.conversaciones (chat_id, area_id, project_id, canal, thread_id)
    VALUES (p_chat_id, p_area_id, p_project_id, p_canal, p_thread_id)
    ON CONFLICT (chat_id, project_id, area_id, thread_id) DO NOTHING;
    SELECT id INTO cid FROM memoria.conversaciones
    WHERE chat_id = p_chat_id AND project_id = p_project_id
      AND area_id = p_area_id AND thread_id = p_thread_id;
    IF p_user_contenido IS NOT NULL AND p_user_contenido <> '' THEN
        INSERT INTO memoria.mensajes (conversacion_id, rol, contenido, embedding)
        VALUES (cid, 'user', p_user_contenido, p_user_emb);
    END IF;
    IF p_asst_contenido IS NOT NULL AND p_asst_contenido <> '' THEN
        INSERT INTO memoria.mensajes (conversacion_id, rol, contenido, embedding)
        VALUES (cid, 'assistant', p_asst_contenido, p_asst_emb);
    END IF;
END;
$$;

-- Consolidación (summarización, SOTA Letta/Redis "FIFO + recursive summary"): guarda el
-- resumen de la conversación y marca como consolidados EXACTAMENTE los mensajes con ts <= p_hasta_ts.
-- Clave completa (chat_id, project_id, area_id, thread_id) también para root.
CREATE OR REPLACE FUNCTION memoria.set_resumen(
    p_chat_id    BIGINT,
    p_thread_id  TEXT,
    p_resumen    TEXT,
    p_hasta_ts   TIMESTAMPTZ,
    p_project_id TEXT,
    p_area_id    TEXT
)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
    cid BIGINT;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'identidad no mapeada (fail-closed)';
    END IF;
    IF NOT r.es_root THEN
        IF NOT (p_area_id = ANY(r.area_ids)) OR p_project_id <> r.project_id THEN
            RAISE EXCEPTION 'área/proyecto no autorizado para esta identidad';
        END IF;
    END IF;
    SELECT id INTO cid FROM memoria.conversaciones
    WHERE chat_id = p_chat_id AND project_id = p_project_id
      AND area_id = p_area_id AND thread_id = p_thread_id;
    IF cid IS NULL THEN
        RAISE EXCEPTION 'conversación fuera del scope de esta identidad';
    END IF;
    UPDATE memoria.conversaciones SET resumen = p_resumen, resumen_at = now() WHERE id = cid;
    UPDATE memoria.mensajes SET consolidado = true
    WHERE conversacion_id = cid AND ts <= p_hasta_ts;
END;
$$;

-- Resolver el binding de un topic de Telegram → (project_id, area_id, enabled).
-- Devuelve 0 filas si no existe binding o si el caller no-root no tiene ese scope en su rol.
CREATE OR REPLACE FUNCTION memoria.resolve_topic_binding(
    p_chat_id   BIGINT,
    p_thread_id BIGINT
)
RETURNS TABLE(project_id TEXT, area_id TEXT, enabled BOOLEAN)
LANGUAGE plpgsql SECURITY DEFINER STABLE AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RETURN;  -- fail-closed: identidad no mapeada
    END IF;
    IF r.es_root THEN
        RETURN QUERY
            SELECT b.project_id, b.area_id, b.enabled
            FROM memoria.telegram_topic_bindings b
            WHERE b.chat_id = p_chat_id AND b.thread_id = p_thread_id;
    ELSE
        -- no-root: solo ve bindings de SU project + área (sin fuga de metadata cross-tenant)
        RETURN QUERY
            SELECT b.project_id, b.area_id, b.enabled
            FROM memoria.telegram_topic_bindings b
            WHERE b.chat_id = p_chat_id AND b.thread_id = p_thread_id
              AND b.project_id = r.project_id
              AND b.area_id = ANY(r.area_ids);
    END IF;
END;
$$;

-- Crear/actualizar el binding de un topic. SECURITY DEFINER: la identidad debe ser root o
-- tener el área/proyecto en su scope. Es la única vía de escritura del mapeo (no directa).
CREATE OR REPLACE FUNCTION memoria.bind_topic(
    p_chat_id    BIGINT,
    p_thread_id  BIGINT,
    p_topic_name TEXT,
    p_project_id TEXT,
    p_area_id    TEXT
)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'identidad no mapeada (fail-closed)';
    END IF;
    IF NOT r.es_root THEN
        IF NOT (p_area_id = ANY(r.area_ids)) OR p_project_id <> r.project_id THEN
            RAISE EXCEPTION 'área/proyecto no autorizado para esta identidad';
        END IF;
    END IF;
    INSERT INTO memoria.telegram_topic_bindings (chat_id, thread_id, project_id, area_id, topic_name)
    VALUES (p_chat_id, p_thread_id, p_project_id, p_area_id, p_topic_name)
    ON CONFLICT (chat_id, thread_id) DO UPDATE
        SET project_id = EXCLUDED.project_id,
            area_id    = EXCLUDED.area_id,
            topic_name = EXCLUDED.topic_name,
            updated_at = now();
END;
$$;

-- Auto-binding atómico (ADR-0016): INSERT solo si (chat_id, thread_id) no existe. El primero gana
-- y nunca hace last-writer-wins sobre area_id — cierra la carrera del primer mensaje concurrente.
CREATE OR REPLACE FUNCTION memoria.bind_topic_if_absent(
    p_chat_id    BIGINT,
    p_thread_id  BIGINT,
    p_topic_name TEXT,
    p_project_id TEXT,
    p_area_id    TEXT
)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'identidad no mapeada (fail-closed)';
    END IF;
    IF NOT r.es_root THEN
        IF NOT (p_area_id = ANY(r.area_ids)) OR p_project_id <> r.project_id THEN
            RAISE EXCEPTION 'área/proyecto no autorizado para esta identidad';
        END IF;
    END IF;
    INSERT INTO memoria.telegram_topic_bindings (chat_id, thread_id, project_id, area_id, topic_name)
    VALUES (p_chat_id, p_thread_id, p_project_id, p_area_id, p_topic_name)
    ON CONFLICT (chat_id, thread_id) DO NOTHING;
END;
$$;
