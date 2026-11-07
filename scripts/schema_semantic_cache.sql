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
-- UNIQUE por prompt: evita duplicados bajo escritura concurrente y permite UPSERT.
ALTER TABLE memoria.cache_semantica DROP CONSTRAINT IF EXISTS uq_cache_prompt;
ALTER TABLE memoria.cache_semantica ADD CONSTRAINT uq_cache_prompt UNIQUE (area_id, project_id, prompt_hash);

-- Función SECURITY DEFINER: lookup semántico con scope aplicado internamente.
-- Devuelve la respuesta cacheada si cosine >= p_umbral DENTRO del área permitida; si no, NULL.
-- Deterministica (distancia, luego ts DESC) e incrementa hit_count en el acierto.
CREATE OR REPLACE FUNCTION memoria.cache_lookup(
    p_emb vector,
    p_umbral FLOAT8 DEFAULT 0.95
)
RETURNS TABLE(respuesta TEXT, score FLOAT8)
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    r memoria.identidades%ROWTYPE;
    best_id BIGINT;
    best_resp TEXT;
    best_score FLOAT8;
BEGIN
    SELECT * INTO r FROM memoria.identidades WHERE db_role = session_user;
    IF NOT FOUND THEN
        RETURN;  -- fail-closed
    END IF;
    IF r.es_root THEN
        SELECT cs.id, cs.respuesta, 1 - (cs.embedding <=> p_emb)
        INTO best_id, best_resp, best_score
        FROM memoria.cache_semantica cs
        WHERE 1 - (cs.embedding <=> p_emb) >= p_umbral
        ORDER BY cs.embedding <=> p_emb, cs.ts DESC
        LIMIT 1;
    ELSE
        SELECT cs.id, cs.respuesta, 1 - (cs.embedding <=> p_emb)
        INTO best_id, best_resp, best_score
        FROM memoria.cache_semantica cs
        WHERE cs.project_id = r.project_id
          AND cs.area_id = ANY(r.area_ids)
          AND 1 - (cs.embedding <=> p_emb) >= p_umbral
        ORDER BY cs.embedding <=> p_emb, cs.ts DESC
        LIMIT 1;
    END IF;
    IF best_id IS NOT NULL THEN
        UPDATE memoria.cache_semantica SET hit_count = hit_count + 1 WHERE id = best_id;
        RETURN QUERY SELECT best_resp, best_score;
    END IF;
END;
$$;

-- RLS: solo el dueño (función SECURITY DEFINER)
ALTER TABLE memoria.cache_semantica ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS solo_dueño_cache ON memoria.cache_semantica;
CREATE POLICY solo_dueño_cache ON memoria.cache_semantica USING (current_user = 'postgres');
ALTER TABLE memoria.cache_semantica FORCE ROW LEVEL SECURITY;

-- Escritura SECURITY DEFINER: valida el área/proyecto contra el scope de session_user.
-- Cierra el envenenamiento cross-tenant (un rol no puede cachear en área ajena).
CREATE OR REPLACE FUNCTION memoria.cache_guardar(
    p_area_id TEXT, p_project_id TEXT, p_prompt_hash TEXT,
    p_query TEXT, p_respuesta TEXT, p_emb vector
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
    INSERT INTO memoria.cache_semantica (area_id, project_id, prompt_hash, query, respuesta, embedding)
    VALUES (p_area_id, p_project_id, p_prompt_hash, p_query, p_respuesta, p_emb)
    ON CONFLICT (area_id, project_id, prompt_hash)
    DO UPDATE SET query = EXCLUDED.query, respuesta = EXCLUDED.respuesta,
                  embedding = EXCLUDED.embedding, ts = now();
END;
$$;
