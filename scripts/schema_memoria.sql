-- schema_memoria.sql — memoria unificada en Postgres + pgvector (ADR-0012)
-- Un solo motor: grafo + embeddings + chunks + RLS.
--
-- AUTORIZACIÓN (no GUC inyectable): el scope se aplica DENTRO de una función
-- SECURITY DEFINER (memoria.buscar) que valida la identidad contra memoria.identidades
-- y aplica el filtro en el WHERE. El cliente (rol memoria_app) NO puede escribir estado
-- de autorización: solo puede llamar a la función. RLS deniega acceso directo a tablas.

-- 1. Extensión
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Identidades: cada sub mapea a un rol de BD (db_role). session_user => sub.
CREATE TABLE IF NOT EXISTS memoria.identidades (
    sub        TEXT PRIMARY KEY,
    db_role    TEXT NOT NULL UNIQUE,   -- rol Postgres que autentica a este sub
    project_id TEXT NOT NULL,
    area_ids   TEXT[] NOT NULL DEFAULT '{}',
    es_root    BOOLEAN NOT NULL DEFAULT false
);

-- 3. Entidades (nodos del grafo) con embedding en la MISMA fila + temporalidad (REQ-MEM-02)
CREATE TABLE IF NOT EXISTS memoria.entidades (
    id          BIGSERIAL PRIMARY KEY,
    ref         TEXT NOT NULL UNIQUE,
    tipo        TEXT NOT NULL,
    project_id  TEXT NOT NULL,
    area_ids    TEXT[] NOT NULL DEFAULT '{}',
    estado      TEXT,
    contenido   TEXT,
    embedding   vector(384),
    valid_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    invalid_at  TIMESTAMPTZ,           -- NULL = vigente; fijado = expirado/retractado
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 4. Aristas (relaciones del grafo)
CREATE TABLE IF NOT EXISTS memoria.aristas (
    id          BIGSERIAL PRIMARY KEY,
    origen_id   BIGINT NOT NULL REFERENCES memoria.entidades(id) ON DELETE CASCADE,
    destino_id  BIGINT NOT NULL REFERENCES memoria.entidades(id) ON DELETE CASCADE,
    tipo_rel    TEXT NOT NULL,
    metadata    JSONB NOT NULL DEFAULT '{}',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 5. Chunks de memoria semántica (transversal)
CREATE TABLE IF NOT EXISTS memoria.chunks (
    id          BIGSERIAL PRIMARY KEY,
    ref         TEXT NOT NULL,
    project_id  TEXT NOT NULL,
    area_ids    TEXT[] NOT NULL DEFAULT '{}',
    texto       TEXT NOT NULL,
    embedding   vector(384),
    valid_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    invalid_at  TIMESTAMPTZ,
    score_meta  JSONB NOT NULL DEFAULT '{}'
);

-- 6. Índices HNSW (coseno) y de filtrado
CREATE INDEX IF NOT EXISTS idx_entidades_emb ON memoria.entidades
    USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_emb ON memoria.chunks
    USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_entidades_project ON memoria.entidades (project_id);
CREATE INDEX IF NOT EXISTS idx_chunks_project ON memoria.chunks (project_id);
CREATE INDEX IF NOT EXISTS idx_aristas_origen ON memoria.aristas (origen_id);
CREATE INDEX IF NOT EXISTS idx_aristas_destino ON memoria.aristas (destino_id);

-- 7. Función SECURITY DEFINER: scope desde session_user (rol autenticado), NO de un parámetro.
CREATE OR REPLACE FUNCTION memoria.buscar(p_emb vector, p_limit INT DEFAULT 5)
RETURNS TABLE(ref TEXT, project_id TEXT, area_ids TEXT[], tipo TEXT, estado TEXT, score FLOAT8)
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RETURN;  -- fail-closed: rol no mapeado => 0 resultados
    END IF;
    IF r.es_root THEN
        RETURN QUERY
            SELECT e.ref, e.project_id, e.area_ids, e.tipo, e.estado,
                   1 - (e.embedding <=> p_emb) AS score
            FROM memoria.entidades e
            WHERE (e.invalid_at IS NULL OR e.invalid_at > now())
            ORDER BY e.embedding <=> p_emb
            LIMIT p_limit;
    ELSE
        RETURN QUERY
            SELECT e.ref, e.project_id, e.area_ids, e.tipo, e.estado,
                   1 - (e.embedding <=> p_emb) AS score
            FROM memoria.entidades e
            WHERE e.project_id = r.project_id
              AND e.area_ids && r.area_ids
              AND (e.invalid_at IS NULL OR e.invalid_at > now())
            ORDER BY e.embedding <=> p_emb
            LIMIT p_limit;
    END IF;
END;
$$;

-- 7b. Retractar/invalidar un hecho (temporalidad, REQ-MEM-02). SECURITY DEFINER:
--     solo el dueño del scope puede invalidar (root = cualquier ref; no-root = su project+área).
CREATE OR REPLACE FUNCTION memoria.invalidar(p_ref TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
    n INT;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'identidad no mapeada (fail-closed)';
    END IF;
    IF r.es_root THEN
        UPDATE memoria.entidades SET invalid_at = now() WHERE ref = p_ref;
        GET DIAGNOSTICS n = ROW_COUNT;
        UPDATE memoria.chunks SET invalid_at = now() WHERE ref = p_ref;
    ELSE
        UPDATE memoria.entidades SET invalid_at = now()
        WHERE ref = p_ref AND project_id = r.project_id AND area_ids && r.area_ids;
        GET DIAGNOSTICS n = ROW_COUNT;
        UPDATE memoria.chunks SET invalid_at = now()
        WHERE ref = p_ref AND project_id = r.project_id AND area_ids && r.area_ids;
    END IF;
    IF n = 0 THEN
        RAISE EXCEPTION 'ref % fuera del scope de esta identidad', p_ref;
    END IF;
END;
$$;

-- 8. RLS: denegar acceso directo a tablas (solo la función SECURITY DEFINER, dueña, puede).
--    current_user dentro de una función SECURITY DEFINER = el dueño (postgres) => permite.
--    Cualquier cliente (memoria_app) consultando la tabla directamente => current_user != postgres => denegado.
ALTER TABLE memoria.entidades ENABLE ROW LEVEL SECURITY;
ALTER TABLE memoria.aristas   ENABLE ROW LEVEL SECURITY;
ALTER TABLE memoria.chunks    ENABLE ROW LEVEL SECURITY;
ALTER TABLE memoria.identidades ENABLE ROW LEVEL SECURITY;

CREATE POLICY solo_dueño_entidades ON memoria.entidades USING (current_user = 'postgres');
CREATE POLICY solo_dueño_aristas   ON memoria.aristas   USING (current_user = 'postgres');
CREATE POLICY solo_dueño_chunks    ON memoria.chunks    USING (current_user = 'postgres');
CREATE POLICY solo_dueño_ids       ON memoria.identidades USING (current_user = 'postgres');

-- 9. FORCE RLS (aplica incluso al dueño — la función SECURITY DEFINER sigue funcionando
--    porque current_user dentro de ella es el dueño 'postgres')
ALTER TABLE memoria.entidades  FORCE ROW LEVEL SECURITY;
ALTER TABLE memoria.aristas    FORCE ROW LEVEL SECURITY;
ALTER TABLE memoria.chunks     FORCE ROW LEVEL SECURITY;
ALTER TABLE memoria.identidades FORCE ROW LEVEL SECURITY;

-- 10. Core memory (working memory in-context, SOTA Letta/MemGPT "memory blocks"):
--     bloques etiquetados editables por el agente, persistidos por identidad (sub desde session_user).
CREATE TABLE IF NOT EXISTS memoria.core_memory (
    id         BIGSERIAL PRIMARY KEY,
    sub        TEXT NOT NULL REFERENCES memoria.identidades(sub) ON DELETE CASCADE,
    bloque     TEXT NOT NULL,           -- ej: 'persona', 'hechos_activos', 'preferencias'
    contenido  TEXT NOT NULL,
    ts         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (sub, bloque)
);
ALTER TABLE memoria.core_memory ENABLE ROW LEVEL SECURITY;
CREATE POLICY solo_dueño_core ON memoria.core_memory USING (current_user = 'postgres');
ALTER TABLE memoria.core_memory FORCE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION memoria.core_append(p_bloque TEXT, p_contenido TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN RAISE EXCEPTION 'identidad no mapeada (fail-closed)'; END IF;
    INSERT INTO memoria.core_memory (sub, bloque, contenido) VALUES (r.sub, p_bloque, p_contenido)
    ON CONFLICT (sub, bloque) DO UPDATE
        SET contenido = memoria.core_memory.contenido || E'\n' || EXCLUDED.contenido, ts = now();
END;
$$;

CREATE OR REPLACE FUNCTION memoria.core_replace(p_bloque TEXT, p_contenido TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN RAISE EXCEPTION 'identidad no mapeada (fail-closed)'; END IF;
    INSERT INTO memoria.core_memory (sub, bloque, contenido) VALUES (r.sub, p_bloque, p_contenido)
    ON CONFLICT (sub, bloque) DO UPDATE SET contenido = EXCLUDED.contenido, ts = now();
END;
$$;

-- Extracción automática sesión→hecho (SOTA Redis Agent Memory "asynchronous extraction"):
-- inserta/actualiza un hecho extraído de la conversación como entidad vigente.
CREATE OR REPLACE FUNCTION memoria.agregar_hecho(
    p_ref TEXT, p_tipo TEXT, p_project_id TEXT, p_area_id TEXT, p_contenido TEXT, p_emb vector
)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN RAISE EXCEPTION 'identidad no mapeada (fail-closed)'; END IF;
    IF NOT r.es_root THEN
        IF p_area_id <> ANY(r.area_ids) OR p_project_id <> r.project_id THEN
            RAISE EXCEPTION 'área/proyecto no autorizado para esta identidad';
        END IF;
    END IF;
    INSERT INTO memoria.entidades (ref, tipo, project_id, area_ids, estado, contenido, embedding, valid_at)
    VALUES (p_ref, p_tipo, p_project_id, ARRAY[p_area_id], 'hecho', p_contenido, p_emb, now())
    ON CONFLICT (ref) DO UPDATE
        SET contenido = EXCLUDED.contenido, valid_at = now(), invalid_at = NULL;
END;
$$;
