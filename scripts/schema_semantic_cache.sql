-- schema_semantic_cache.sql — semantic cache custom sobre pgvector (ADR-0013/0014)
-- Evita re-llamar al LLM cuando un query es semánticamente similar a uno cacheado.
-- Aislamiento por área ANTES del cosine (scope del PDP) para no devolver respuesta de otra área.

CREATE TABLE IF NOT EXISTS memoria.cache_semantica (
    id          BIGSERIAL PRIMARY KEY,
    area_id     TEXT NOT NULL,
    project_id  TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    query       TEXT NOT NULL,
    respuesta   TEXT NOT NULL,
    embedding   vector(384),
    hit_count   INT NOT NULL DEFAULT 0,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_cache_emb ON memoria.cache_semantica USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_cache_area ON memoria.cache_semantica (area_id, project_id);

-- Función SECURITY DEFINER: lookup semántico con scope aplicado internamente.
-- Devuelve la respuesta cacheada si cosine >= p_umbral DENTRO del área permitida; si no, NULL.
CREATE OR REPLACE FUNCTION memoria.cache_lookup(
    p_sub TEXT,
    p_emb vector,
    p_umbral FLOAT8 DEFAULT 0.95
)
RETURNS TABLE(respuesta TEXT, score FLOAT8)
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
            SELECT cs.respuesta, 1 - (cs.embedding <=> p_emb) AS score
            FROM memoria.cache_semantica cs
            WHERE 1 - (cs.embedding <=> p_emb) >= p_umbral
            ORDER BY cs.embedding <=> p_emb
            LIMIT 1;
    ELSE
        RETURN QUERY
            SELECT cs.respuesta, 1 - (cs.embedding <=> p_emb) AS score
            FROM memoria.cache_semantica cs
            WHERE cs.project_id = r.project_id
              AND cs.area_id = ANY(r.area_ids)
              AND 1 - (cs.embedding <=> p_emb) >= p_umbral
            ORDER BY cs.embedding <=> p_emb
            LIMIT 1;
    END IF;
END;
$$;

-- RLS: solo el dueño (función SECURITY DEFINER)
ALTER TABLE memoria.cache_semantica ENABLE ROW LEVEL SECURITY;
CREATE POLICY solo_dueño_cache ON memoria.cache_semantica USING (current_user = 'postgres');
ALTER TABLE memoria.cache_semantica FORCE ROW LEVEL SECURITY;
