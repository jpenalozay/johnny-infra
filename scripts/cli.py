#!/usr/bin/env python3
"""cli.py — única vía de escritura al estado (state.db). El operador/agente NO edita .md ni SQL a mano.

Validaciones en la capa de escritura (invariantes): transición de estado legal, FK, sin dangling.

Uso:
    python3 scripts/cli.py req-set <id> <estado>       # draft|approved|satisfied|deprecated
    python3 scripts/cli.py req-link-adr <id> <adr_id>
    python3 scripts/cli.py req-link-diseno <id> <componente>
    python3 scripts/cli.py req-link-test <id> <test_ref>
    python3 scripts/cli.py reify                            # genera los .md desde la BD
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import trace_db

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "state.db"

LEGAL_TRANSITIONS = {
    "draft": {"draft", "approved", "deprecated"},
    "approved": {"approved", "satisfied", "deprecated", "draft"},
    "satisfied": {"satisfied", "approved", "draft", "deprecated"},
    "deprecated": {"deprecated", "draft"},
}
STATES = {"draft", "approved", "satisfied", "deprecated"}


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB)
    c.execute("PRAGMA foreign_keys=ON")
    c.row_factory = sqlite3.Row
    return c


def _log(c: sqlite3.Connection, nivel: str, actor: str, evento: str, detalle: str = "") -> None:
    c.execute("INSERT INTO logs(nivel,actor,evento,detalle) VALUES(?,?,?,?)",
              (nivel, actor, evento, detalle))


def _audit(actor: str, action: str, entity: str, detail: str = "") -> None:
    """Registra el evento en trace.db (auditoría append-only)."""
    import audit
    try:
        audit.append(actor, action, "REQ" if entity.startswith("REQ-") else "STATE",
                     entity, detail)
    except Exception as e:
        # la auditoría no debe bloquear la mutación, pero SÍ debe ser visible (gobernanza)
        print(f"[warn] auditoría no disponible: {e}", file=sys.stderr)


def _regenerate() -> None:
    """Regenera la proyección docs/ desde state.db tras una mutación.

    La mutación ya está commiteada; si la regeneración falla, se reporta a stderr (no en
    silencio) y docs/ queda desactualizado hasta re-sincronizar con pipeline.py o reify.
    """
    import subprocess
    try:
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "generate.py")],
                           cwd=ROOT, capture_output=True, timeout=30)
        if r.returncode != 0:
            print(f"[warn] regeneración de docs/ falló (exit {r.returncode}): "
                  f"{(r.stderr or '').strip()[:200]}", file=sys.stderr)
    except Exception as e:
        print(f"[warn] regeneración de docs/ no disponible: {e}", file=sys.stderr)


def req_set(rid: str, nuevo: str) -> None:
    if nuevo not in STATES:
        print(f"estado inválido: {nuevo} (válidos: {sorted(STATES)})")
        sys.exit(2)
    c = conn()
    try:
        cur = c.execute("SELECT estado FROM requisitos WHERE id=?", (rid,)).fetchone()
        if not cur:
            print(f"requisito inexistente: {rid}")
            sys.exit(1)
        actual = cur["estado"]
        if nuevo not in LEGAL_TRANSITIONS.get(actual, set()):
            print(f"transición ilegal: {actual} -> {nuevo}")
            sys.exit(1)
        # validación de invariantes: aprobar requiere diseño; satisfacer requiere test
        if nuevo == "approved":
            nd = c.execute("SELECT COUNT(*) FROM requisito_diseno WHERE requisito_id=?", (rid,)).fetchone()[0]
            if nd == 0:
                print(f"no se puede pasar a approved: {rid} no tiene diseño (usa req-link-diseno primero)")
                sys.exit(1)
        if nuevo == "satisfied":
            nt = c.execute("SELECT COUNT(*) FROM requisito_test WHERE requisito_id=?", (rid,)).fetchone()[0]
            if nt == 0:
                print(f"no se puede pasar a satisfied: {rid} no tiene test (usa req-link-test primero)")
                sys.exit(1)
        c.execute("UPDATE requisitos SET estado=? WHERE id=?", (nuevo, rid))
        _log(c, "info", "cli", f"requisito {rid} estado {actual}->{nuevo}")
        c.commit()
    finally:
        c.close()
    _audit("cli", "req-set", rid, f"{actual}->{nuevo}")
    _regenerate()
    print(f"{rid}: {actual} -> {nuevo}")


# Whitelist de tablas/columnas enlazables vía link() (evita SQL dinámico arbitrario).
_LINK_TABLES = {
    "requisito_diseno": {"componente"},
    "requisito_test": {"test_ref"},
}


def link(rid: str, table: str, col: str, valor: str) -> None:
    cols_ok = _LINK_TABLES.get(table)
    if not cols_ok or col not in cols_ok:
        print(f"tabla/columna no permitida: {table}.{col}", file=sys.stderr)
        sys.exit(1)
    c = conn()
    cur = c.execute("SELECT id FROM requisitos WHERE id=?", (rid,)).fetchone()
    if not cur:
        print(f"requisito inexistente: {rid}")
        sys.exit(1)
    c.execute(f"INSERT OR REPLACE INTO {table} (requisito_id, {col}) VALUES(?,?)", (rid, valor))
    _log(c, "info", "cli", f"enlace {table}#{rid} = {valor}")
    c.commit()
    _audit("cli", "link", rid, f"{table}:{valor}")
    _regenerate()
    print(f"{rid} -> {table}.{col} = {valor}")
    c.close()


def link_adr(rid: str, adr_id: str) -> None:
    c = conn()
    if not c.execute("SELECT id FROM adrs WHERE id=?", (adr_id,)).fetchone():
        print(f"ADR inexistente: {adr_id}")
        sys.exit(1)
    if not c.execute("SELECT id FROM requisitos WHERE id=?", (rid,)).fetchone():
        print(f"requisito inexistente: {rid}")
        sys.exit(1)
    c.execute("INSERT OR REPLACE INTO requisito_adr(requisito_id, adr_id) VALUES(?,?)", (rid, adr_id))
    c.execute("UPDATE requisitos SET adr_id=? WHERE id=?", (adr_id, rid))
    _log(c, "info", "cli", f"requisito {rid} -> ADR {adr_id}")
    c.commit()
    _audit("cli", "link-adr", rid, adr_id)
    _regenerate()
    print(f"{rid} -> ADR {adr_id}")
    c.close()


def reify() -> None:
    import subprocess
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "generate.py")])
    sys.exit(r.returncode)


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(2)
    cmd = args[0]
    if cmd == "req-set" and len(args) == 3:
        req_set(args[1], args[2])
    elif cmd == "req-link-diseno" and len(args) == 3:
        link(args[1], "requisito_diseno", "componente", args[2])
    elif cmd == "req-link-test" and len(args) == 3:
        link(args[1], "requisito_test", "test_ref", args[2])
    elif cmd == "req-link-adr" and len(args) == 3:
        link_adr(args[1], args[2])
    elif cmd == "reify":
        reify()
    else:
        print(__doc__)
        sys.exit(2)
