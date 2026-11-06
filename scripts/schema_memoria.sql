-- schema_memoria.sql — memoria unificada en Postgres + pgvector (ADR-0012)
-- Reemplaza Qdrant + memoria-gateway. Un solo motor: grafo + embeddings + chunks + RLS.

-- 1. Extensión
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Entidades (nodos del grafo) con embedding en la MISMA fila (consistencia ACID)
CREATE TABLE IF NOT EXISTS memoria.entidades (
    id          BIGSERIAL PRIMARY KEY,
    ref         TEXT NOT NULL UNIQUE,          -- identificador canónico (SOL-001, REQ-..., doc-N)
    tipo        TEXT NOT NULL,                  -- solicitud | requisito | adr | documento | entidad | usuario | area | rol
    project_id  TEXT NOT NULL,                  -- tenant
    area_ids    TEXT[] NOT NULL DEFAULT '{}',   -- pertenencia múltiple
    estado      TEXT,
    contenido   TEXT,                           -- texto fuente (para re-embedding / debugg)
    embedding   vector(384),                    -- modelo multilingual 384-dim
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 3. Aristas (relaciones del grafo)
CREATE TABLE IF NOT EXISTS memoria.aristas (
    id          BIGSERIAL PRIMARY KEY,
    origen_id   BIGINT NOT NULL REFERENCES memoria.entidades(id) ON DELETE CASCADE,
    destino_id  BIGINT NOT NULL REFERENCES memoria.entidades(id) ON DELETE CASCADE,
    tipo_rel    TEXT NOT NULL,                  -- PERTENECE_A | CONTIENE | TIENE_ROL | PUEDE | RELACIONA_CON | ACCEDIO
    metadata    JSONB NOT NULL DEFAULT '{}',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 4. Chunks de memoria semántica (transversal)
CREATE TABLE IF NOT EXISTS memoria.chunks (
    id          BIGSERIAL PRIMARY KEY,
    ref         TEXT NOT NULL,
    project_id  TEXT NOT NULL,
    area_ids    TEXT[] NOT NULL DEFAULT '{}',
    texto       TEXT NOT NULL,
    embedding   vector(384),
    score_meta  JSONB NOT NULL DEFAULT '{}'
);

-- 5. Índices HNSW (coseno) y de filtrado
CREATE INDEX IF NOT EXISTS idx_entidades_emb ON memoria.entidades
    USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_emb ON memoria.chunks
    USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_entidades_project ON memoria.entidades (project_id);
CREATE INDEX IF NOT EXISTS idx_chunks_project ON memoria.chunks (project_id);
CREATE INDEX IF NOT EXISTS idx_aristas_origen ON memoria.aristas (origen_id);
CREATE INDEX IF NOT EXISTS idx_aristas_destino ON memoria.aristas (destino_id);

-- 6. RLS: enforcement de acceso por tenant/área (fail-closed)
ALTER TABLE memoria.entidades ENABLE ROW LEVEL SECURITY;
ALTER TABLE memoria.aristas   ENABLE ROW LEVEL SECURITY;
ALTER TABLE memoria.chunks    ENABLE ROW LEVEL SECURITY;

-- scope del usuario = current_setting('app.area_ids', true) + 'app.project_id'
-- root ('*') => sin restricción. Sin setting => sin acceso (deny por defecto).
CREATE POLICY entidades_scope ON memoria.entidades
    USING (
        current_setting('app.area_ids', true) = '*'
        OR (
            project_id = current_setting('app.project_id', true)
            AND area_ids && string_to_array(current_setting('app.area_ids', true), ',')::text[]
        )
    );

CREATE POLICY aristas_scope ON memoria.aristas
    USING (
        current_setting('app.area_ids', true) = '*'
        OR EXISTS (
            SELECT 1 FROM memoria.entidades o
            WHERE o.id = origen_id
              AND (o.project_id = current_setting('app.project_id', true)
                   AND o.area_ids && string_to_array(current_setting('app.area_ids', true), ',')::text[])
        )
    );

CREATE POLICY chunks_scope ON memoria.chunks
    USING (
        current_setting('app.area_ids', true) = '*'
        OR (
            project_id = current_setting('app.project_id', true)
            AND area_ids && string_to_array(current_setting('app.area_ids', true), ',')::text[]
        )
    );

-- 7. FORCE RLS (ni el dueño ve fuera de su scope por accidente)
ALTER TABLE memoria.entidades FORCE ROW LEVEL SECURITY;
ALTER TABLE memoria.aristas   FORCE ROW LEVEL SECURITY;
ALTER TABLE memoria.chunks    FORCE ROW LEVEL SECURITY;
