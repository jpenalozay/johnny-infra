-- Esquema de trazabilidad y auditoría (SQLite, append-only + hash encadenado)
-- Creado por scripts/audit_schema.sql. DB: johnny-infra/trace.db

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- Eventos inmutables: cada cambio de estado de un artefacto es un evento nuevo.
-- Nada se edita ni borra; una corrección es un evento nuevo (event sourcing).
CREATE TABLE IF NOT EXISTS events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    actor        TEXT    NOT NULL,          -- quién (operador / agente / décimo hombre)
    action       TEXT    NOT NULL,          -- create/update/deprecate/supersede/approve/...
    entity_type  TEXT    NOT NULL,          -- SOL / REQ / ADR / DESIGN / TEST
    entity_id    TEXT    NOT NULL,          -- SOL-1, REQ-SEC-01, ADR-0001, ...
    detail       TEXT,                      -- descripción del cambio
    prev_hash    TEXT,                      -- hash del evento anterior (cadena)
    hash         TEXT                       -- hash de este evento (tamper-evident)
);

-- Índices de consulta (auditoría por entidad y por tiempo)
CREATE INDEX IF NOT EXISTS idx_events_entity ON events(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
