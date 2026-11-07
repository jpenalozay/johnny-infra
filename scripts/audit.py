#!/usr/bin/env python3
"""audit.py — event log append-only en SQLite con hash encadenado (tamper-evident).

Cada cambio es un evento inmutable. Una corrección es un evento nuevo, nunca una edición.
El hash de cada evento encadena el hash del anterior: cualquier alteración se detecta.

Uso:
    python3 scripts/audit.py append <actor> <action> <tipo> <id> [detalle]
    python3 scripts/audit.py verify
    python3 scripts/audit.py log [N]
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "trace.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    actor       TEXT NOT NULL,
    action      TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id   TEXT NOT NULL,
    detail      TEXT,
    prev_hash   TEXT,
    hash        TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_entity ON events(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
"""


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB, timeout=15.0)  # segundos de espera por lock (evita 'database is locked')
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")  # ms de espera por lock, además del timeout de conexión
    c.execute("PRAGMA foreign_keys=ON")
    c.executescript(SCHEMA)
    return c


def _hash(prev_hash, ts, actor, action, entity_type, entity_id, detail) -> str:
    payload = json.dumps(
        [prev_hash, ts, actor, action, entity_type, entity_id, detail],
        sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def append(actor: str, action: str, entity_type: str, entity_id: str, detail: str = "") -> int:
    """Escribe un evento inmutable y devuelve su id.

    Reintenta ante contención de lock (concurrente): con busy_timeout + backoff, la escritura
    append-only no debe caerse por 'database is locked'.
    """
    last_err: Exception | None = None
    for attempt in range(5):
        c = None
        try:
            c = _conn()
            # cierra el TOCTOU: leer hash e insertar en una sola transacción
            c.execute("BEGIN IMMEDIATE")
            ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            last = c.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
            prev = last[0] if last else None
            h = _hash(prev, ts, actor, action, entity_type, entity_id, detail)
            c.execute(
                "INSERT INTO events(ts,actor,action,entity_type,entity_id,detail,prev_hash,hash) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (ts, actor, action, entity_type, entity_id, detail, prev, h),
            )
            c.commit()
            eid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            c.close()
            return eid
        except sqlite3.OperationalError as e:
            last_err = e
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
            time.sleep(0.1 * (attempt + 1))  # backoff
    raise last_err if last_err else sqlite3.OperationalError("append falló")


def verify() -> tuple[bool, str]:
    """Verifica la integridad de la cadena de hashes."""
    c = _conn()
    rows = c.execute(
        "SELECT id, ts, actor, action, entity_type, entity_id, detail, prev_hash, hash "
        "FROM events ORDER BY id"
    ).fetchall()
    c.close()
    prev = None
    for r in rows:
        eid, ts, actor, action, etype, eid2, detail, prev_hash, h = r
        if prev_hash != prev:
            return False, f"evento {eid}: prev_hash no enlaza"
        calc = _hash(prev, ts, actor, action, etype, eid2, detail)
        if calc != h:
            return False, f"evento {eid}: hash no coincide (alterado)"
        prev = h
    return True, f"{len(rows)} eventos íntegros"


def recent(limit: int = 20) -> list[tuple]:
    c = _conn()
    rows = c.execute(
        "SELECT id, ts, actor, action, entity_type, entity_id, detail "
        "FROM events ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    c.close()
    return rows


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print("uso: audit.py append <actor> <action> <tipo> <id> [detalle] | verify | log [N]")
        sys.exit(2)
    if args[0] == "verify":
        ok, msg = verify()
        print(msg)
        sys.exit(0 if ok else 1)
    elif args[0] == "log":
        n = int(args[1]) if len(args) > 1 else 20
        for r in recent(n):
            print(f"[{r[0]}] {r[1]} {r[2]} {r[3]} {r[4]}:{r[5]} {r[6]}")
    elif args[0] == "append":
        if len(args) < 5:
            print("append <actor> <action> <tipo> <id> [detalle]")
            sys.exit(2)
        actor, action, etype, eid = args[1], args[2], args[3], args[4]
        detail = " ".join(args[5:]) if len(args) > 5 else ""
        eid2 = append(actor, action, etype, eid, detail)
        print(f"evento {eid2} registrado")
    else:
        print(f"comando desconocido: {args[0]}")
        sys.exit(2)
