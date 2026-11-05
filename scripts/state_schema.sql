-- state.db — fuente de verdad del ESTADO de ingeniería (living documentation estricta)
-- Separado de trace.db (auditoría inmutable, ADR-0005/0007). Estado MUTANTE aquí.

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- Solicitudes (origen literal de cada pedido)
CREATE TABLE IF NOT EXISTS solicitudes (
    id             TEXT PRIMARY KEY,      -- SOL-001
    resumen        TEXT NOT NULL,
    origen         TEXT,                  -- Telegram | Johnny (voz) | Johnny (chat) | presencial
    fecha          TEXT,
    autor          TEXT,
    texto_literal  TEXT,                  -- lo que dijo el usuario, palabra por palabra
    interpretacion TEXT,
    estado         TEXT                   -- abierto | convertido | descartado
);

-- ADRs: contenido inmutable + metadatos/estado en BD (antes de requisitos, que la referencian)
CREATE TABLE IF NOT EXISTS adrs (
    id            TEXT PRIMARY KEY,       -- ADR-0001
    titulo        TEXT NOT NULL,
    contenido     TEXT NOT NULL,          -- la Decisión (inmutable)
    status        TEXT,                   -- proposed | accepted | deprecated | superseded
    date          TEXT,
    deciders      TEXT,
    content_hash  TEXT                    -- hash del contenido inmutable
);

-- Requisitos (normalizados, con FKs)
CREATE TABLE IF NOT EXISTS requisitos (
    id            TEXT PRIMARY KEY,       -- REQ-SEC-01
    dominio       TEXT NOT NULL,          -- SEC | MEM | INT | FEAT | NF | GOV
    prioridad     TEXT,                   -- Must | Should | Could
    estado        TEXT NOT NULL,          -- draft | approved | satisfied | deprecated
    descripcion   TEXT NOT NULL,
    origen_sol_id TEXT REFERENCES solicitudes(id),
    adr_id        TEXT REFERENCES adrs(id)  -- ADR que lo decide
);

-- Relaciones de trazabilidad (REQ ↔ ADR / diseño / test) — con FK reales
CREATE TABLE IF NOT EXISTS requisito_adr (
    requisito_id TEXT NOT NULL REFERENCES requisitos(id),
    adr_id       TEXT NOT NULL REFERENCES adrs(id),
    PRIMARY KEY (requisito_id, adr_id)
);
CREATE TABLE IF NOT EXISTS requisito_diseno (
    requisito_id TEXT NOT NULL REFERENCES requisitos(id),
    componente   TEXT NOT NULL,
    PRIMARY KEY (requisito_id, componente)
);
CREATE TABLE IF NOT EXISTS requisito_test (
    requisito_id TEXT NOT NULL REFERENCES requisitos(id),
    test_ref     TEXT NOT NULL,
    PRIMARY KEY (requisito_id, test_ref)
);

-- Documentos: prosa larga modelada como bloques (living-doc estricta)
CREATE TABLE IF NOT EXISTS documentos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo      TEXT NOT NULL,              -- diseno | arquitectura | gobernanza | procesos | operaciones | desarrollo
    seccion   TEXT,
    contenido TEXT NOT NULL,
    orden     INTEGER
);

-- Logs de operación del sistema de ingeniería (append-only, imputables)
CREATE TABLE IF NOT EXISTS logs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    nivel     TEXT NOT NULL,               -- info | warn | error
    actor     TEXT,                        -- operador / docs-agent / cli / etl / generate
    evento    TEXT NOT NULL,               -- que paso
    detalle   TEXT
);

-- Control de migraciones
CREATE TABLE IF NOT EXISTS schema_version (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
