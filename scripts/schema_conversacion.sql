-- schema_conversacion.sql — historial de conversación (ADR-0014)
-- Postgres = ÚNICA fuente de verdad (dato + embeddings). Valkey = caché derivada (hot-path).
-- RLS FORCE por area_id + función SECURITY DEFINER leer_conversacion() (patrón ADR-0012).

CREATE TABLE IF NOT EXISTS memoria.conversaciones (
    id          BIGSERIAL PRIMARY KEY,
    area_id     TEXT NOT NULL,          -- scope de aislamiento (rol/área)
    project_id  TEXT NOT NULL,
    canal       TEXT NOT NULL DEFAULT 'telegram',   -- telegram | whatsapp | app | cli
    thread_id   TEXT NOT NULL,          -- continuidad multi-turno
    resumen     TEXT,                   -- consolidación (summarización) de mensajes viejos
    resumen_at  TIMESTAMPTZ,            -- cuándo se consolidó por última vez
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_conv_area_thread ON memoria.conversaciones (area_id, thread_id, created_at);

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

-- Función SECURITY DEFINER: leer la conversación de una identidad con scope aplicado interno.
-- Espeja memoria.buscar(): el scope sale de memoria.identidades, no del cliente.
CREATE OR REPLACE FUNCTION memoria.leer_conversacion(
    p_thread_id TEXT,
    p_limit INT DEFAULT 50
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
    IF r.es_root THEN
        RETURN QUERY
            SELECT * FROM (
                SELECT m.rol, m.contenido, m.ts, c.canal, c.area_id
                FROM memoria.mensajes m
                JOIN memoria.conversaciones c ON c.id = m.conversacion_id
                WHERE c.thread_id = p_thread_id
                ORDER BY m.ts DESC
                LIMIT p_limit
            ) sub ORDER BY ts ASC;
    ELSE
        RETURN QUERY
            SELECT * FROM (
                SELECT m.rol, m.contenido, m.ts, c.canal, c.area_id
                FROM memoria.mensajes m
                JOIN memoria.conversaciones c ON c.id = m.conversacion_id
                WHERE c.thread_id = p_thread_id
                  AND c.area_id = ANY(r.area_ids)
                  AND c.project_id = r.project_id
                ORDER BY m.ts DESC
                LIMIT p_limit
            ) sub ORDER BY ts ASC;
    END IF;
END;
$$;

-- RLS: negar acceso directo a tablas (solo la función SECURITY DEFINER, dueña).
ALTER TABLE memoria.conversaciones ENABLE ROW LEVEL SECURITY;
ALTER TABLE memoria.mensajes      ENABLE ROW LEVEL SECURITY;
CREATE POLICY solo_dueño_convs ON memoria.conversaciones USING (current_user = 'postgres');
CREATE POLICY solo_dueño_msgs  ON memoria.mensajes      USING (current_user = 'postgres');
ALTER TABLE memoria.conversaciones FORCE ROW LEVEL SECURITY;
ALTER TABLE memoria.mensajes      FORCE ROW LEVEL SECURITY;

-- UNIQUE para upsert atómico (cierra el race de conversaciones duplicadas)
-- Incluye project_id: dos proyectos con el mismo area_id+thread_id NO deben mezclarse.
ALTER TABLE memoria.conversaciones ADD CONSTRAINT uq_conv_area_thread UNIQUE (project_id, area_id, thread_id);

-- Escritura SECURITY DEFINER: valida el área/proyecto contra session_user y escribe atómico.
CREATE OR REPLACE FUNCTION memoria.add_mensaje(
    p_area_id TEXT, p_project_id TEXT, p_thread_id TEXT,
    p_canal TEXT, p_rol TEXT, p_contenido TEXT, p_emb vector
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
    INSERT INTO memoria.conversaciones (area_id, project_id, canal, thread_id)
    VALUES (p_area_id, p_project_id, p_canal, p_thread_id)
    ON CONFLICT (project_id, area_id, thread_id) DO NOTHING;
    SELECT id INTO cid FROM memoria.conversaciones
    WHERE project_id = p_project_id AND area_id = p_area_id AND thread_id = p_thread_id;
    INSERT INTO memoria.mensajes (conversacion_id, rol, contenido, embedding)
    VALUES (cid, p_rol, p_contenido, p_emb);
END;
$$;

-- Consolidación (summarización, SOTA Letta/Redis "FIFO + recursive summary"): guarda el
-- resumen de la conversación y marca como consolidados EXACTAMENTE los mensajes con ts <= p_hasta_ts
-- (los que el llamador leyó y resumió). Evita la race: un mensaje nuevo llegado durante el resumen
-- (ts > p_hasta_ts) NO se marca. Clave completa (project_id, area_id, thread_id) también para root.
CREATE OR REPLACE FUNCTION memoria.set_resumen(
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
    WHERE project_id = p_project_id AND area_id = p_area_id AND thread_id = p_thread_id;
    IF cid IS NULL THEN
        RAISE EXCEPTION 'conversación fuera del scope de esta identidad';
    END IF;
    UPDATE memoria.conversaciones SET resumen = p_resumen, resumen_at = now() WHERE id = cid;
    UPDATE memoria.mensajes SET consolidado = true
    WHERE conversacion_id = cid AND ts <= p_hasta_ts;
END;
$$;
