#!/usr/bin/env python3
"""trace_db.py — check de trazabilidad CONTRA state.db (fuente de verdad).

Reemplaza a trace.py (que validaba la proyección). Valida las invariantes sobre
la BD normalizada (no tautológico): NO se puede aprobar un requisito sin diseño/test.

Uso:
    python3 scripts/trace_db.py            # validar (solo lectura)
    python3 scripts/trace_db.py --impact REQ-SEC-01
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "state.db"

MUST_HAVE_DESIGN = {"approved", "satisfied"}
MUST_HAVE_TEST = {"satisfied"}


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def check() -> tuple[int, list[str]]:
    c = conn()
    violations: list[str] = []

    # 1. requisito aprobado/satisfecho sin diseño
    for r in c.execute(
        "SELECT r.id, r.estado FROM requisitos r WHERE r.estado IN ('approved','satisfied')"
    ).fetchall():
        n_diseno = c.execute(
            "SELECT COUNT(*) FROM requisito_diseno WHERE requisito_id=?", (r["id"],)
        ).fetchone()[0]
        if r["estado"] in MUST_HAVE_DESIGN and n_diseno == 0:
            violations.append(f"{r['id']} ({r['estado']}) sin diseño -> FAIL")
        if r["estado"] in MUST_HAVE_TEST:
            n_test = c.execute(
                "SELECT COUNT(*) FROM requisito_test WHERE requisito_id=?", (r["id"],)
            ).fetchone()[0]
            if n_test == 0:
                violations.append(f"{r['id']} ({r['estado']}) sin test -> FAIL")

    # 2. requisito con adr deprecado/superseded
    for r in c.execute(
        "SELECT r.id, r.adr_id, a.status FROM requisitos r "
        "LEFT JOIN adrs a ON a.id = r.adr_id WHERE r.adr_id IS NOT NULL"
    ).fetchall():
        if r["status"] in ("deprecated", "superseded"):
            violations.append(f"{r['id']} apunta a ADR {r['adr_id']} ({r['status']}) -> FAIL")

    # 3. requisito con origen_sol_id que no existe (FK debería impedirlo, pero por si acaso)
    for r in c.execute(
        "SELECT r.id, r.origen_sol_id FROM requisitos r LEFT JOIN solicitudes s "
        "ON s.id = r.origen_sol_id WHERE r.origen_sol_id IS NOT NULL AND s.id IS NULL"
    ).fetchall():
        violations.append(f"{r['id']} con SOL inexistente {r['origen_sol_id']} -> FAIL")

    # 4. solicitud sin requisitos (SOL huérfana)
    for r in c.execute(
        "SELECT s.id FROM solicitudes s LEFT JOIN requisitos r ON r.origen_sol_id = s.id "
        "WHERE r.id IS NULL"
    ).fetchall():
        violations.append(f"SOL {r['id']} sin requisitos -> FAIL")

    total = c.execute("SELECT COUNT(*) FROM requisitos").fetchone()[0]
    c.close()
    return total, violations


def impact(rid: str) -> None:
    c = conn()
    print(f"Impact assessment de {rid} (contra state.db):")
    # solicitud origen
    sol = c.execute("SELECT origen_sol_id FROM requisitos WHERE id=?", (rid,)).fetchone()
    if sol and sol["origen_sol_id"]:
        print(f"  - solicitud: {sol['origen_sol_id']}")
    # ADR
    adr = c.execute("SELECT adr_id FROM requisitos WHERE id=?", (rid,)).fetchone()
    if adr and adr["adr_id"]:
        print(f"  - ADR: {adr['adr_id']}")
    # relaciones
    for row in c.execute("SELECT componente FROM requisito_diseno WHERE requisito_id=?", (rid,)):
        print(f"  - diseño: {row['componente']}")
    for row in c.execute("SELECT test_ref FROM requisito_test WHERE requisito_id=?", (rid,)):
        print(f"  - test: {row['test_ref']}")
    c.close()


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--impact":
        impact(sys.argv[2])
    else:
        total, violations = check()
        print(f"Validados {total} requisitos (contra state.db).")
        if violations:
            print("\nVIOLACIONES:")
            for v in violations:
                print(f"  - {v}")
            raise SystemExit(1)
        print("Trazabilidad OK (contra BD, no tautológico).")
