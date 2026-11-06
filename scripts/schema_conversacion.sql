-- schema_conversacion.sql — historial de conversación (ADR-0014)
-- Postgres = ÚNICA fuente de verdad (dato + embeddings). Valkey = caché derivada (hot-path).
-- RLS FORCE por area_id + función SECURITY DEFINER leer_conversacion() (patrón ADR-0012).

CREATE TABLE IF NOT EXISTS memoria.conversaciones (
    id          BIGSERIAL PRIMARY KEY,
    area_id     TEXT NOT NULL,          -- scope de aislamiento (rol/área)
    project_id  TEXT NOT NULL,
    canal       TEXT NOT NULL DEFAULT 'telegram',   -- telegram | whatsapp | app | cli
    thread_id   TEXT NOT NULL,          -- continuidad multi-turno
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_conv_area_thread ON memoria.conversaciones (area_id, thread_id, created_at);

CREATE TABLE IF NOT EXISTS memoria.mensajes (
    id               BIGSERIAL PRIMARY KEY,
    conversacion_id  BIGINT NOT NULL REFERENCES memoria.conversaciones(id) ON DELETE CASCADE,
    rol              TEXT NOT NULL,      -- user | assistant | system | tool
    contenido        TEXT NOT NULL,
    embedding        vector(384),        -- para RAG-memoria semántica sobre conversaciones
    ts               TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_msgs_conv_ts ON memoria.mensajes (conversacion_id, ts);
CREATE INDEX IF NOT EXISTS idx_msgs_emb ON memoria.mensajes USING hnsw (embedding vector_cosine_ops);

-- Función SECURITY DEFINER: leer la conversación de una identidad con scope aplicado interno.
-- Espeja memoria.buscar(): el scope sale de memoria.identidades, no del cliente.
CREATE OR REPLACE FUNCTION memoria.leer_conversacion(
    p_sub TEXT,
    p_thread_id TEXT,
    p_limit INT DEFAULT 50
)
RETURNS TABLE(rol TEXT, contenido TEXT, ts TIMESTAMPTZ, canal TEXT, area_id TEXT)
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE sub = p_sub;
    IF NOT FOUND THEN
        RETURN;  -- fail-closed
    END IF;
    IF r.es_root THEN
        RETURN QUERY
            SELECT m.rol, m.contenido, m.ts, c.canal, c.area_id
            FROM memoria.mensajes m
            JOIN memoria.conversaciones c ON c.id = m.conversacion_id
            WHERE c.thread_id = p_thread_id
            ORDER BY m.ts DESC
            LIMIT p_limit;
    ELSE
        RETURN QUERY
            SELECT m.rol, m.contenido, m.ts, c.canal, c.area_id
            FROM memoria.mensajes m
            JOIN memoria.conversaciones c ON c.id = m.conversacion_id
            WHERE c.thread_id = p_thread_id
              AND c.area_id = ANY(r.area_ids)
              AND c.project_id = r.project_id
            ORDER BY m.ts DESC
            LIMIT p_limit;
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
