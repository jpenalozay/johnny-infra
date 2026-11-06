#!/usr/bin/env python3
"""pipeline.py — ciclo documental canónico de punta a punta (Spec-Driven, ADR-0004/0007).

Secuencia:
  1. ETL (migración única): snapshot congelada + docs/adr/ → state.db.
     Corre solo si falta state.db, o con --rebuild (destructivo).
  2. trace_db: verificación de trazabilidad contra state.db (fail si viola invariantes).
  3. generate: proyección state.db → docs/ (build-artifacts .md).

Uso:
  python3 scripts/pipeline.py             # no destructivo (trace_db + generate)
  python3 scripts/pipeline.py --rebuild   # ETL --force + trace_db + generate
  python3 scripts/pipeline.py --etl-only  # solo la migración ETL
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=ROOT,
                          capture_output=True, text=True)


def main() -> int:
    rebuild = "--rebuild" in sys.argv
    etl_only = "--etl-only" in sys.argv

    # 1) ETL — solo si falta la BD (migración única) o se pide reconstruir
    if rebuild or not (ROOT / "state.db").exists():
        args = ["scripts/etl.py"]
        if rebuild:
            args.append("--force")
        print("[1/3] ETL: migrando snapshot + docs/adr → state.db ...", flush=True)
        r = _run(args)
        if r.returncode != 0:
            print(r.stdout or "", r.stderr or "")
            return r.returncode
        print((r.stdout or "").strip())

    if etl_only:
        print("ETL listo (state.db actualizado).")
        return 0

    # 2) trace_db — verificación de trazabilidad (fail si viola invariantes)
    print("[2/3] trace_db: verificando trazabilidad ...", flush=True)
    r = _run(["scripts/trace_db.py"])
    if r.returncode != 0:
        print(r.stdout or "", r.stderr or "")
        print("PIPELINE ABORTADO: violaciones de trazabilidad. Corrige y reintenta.")
        return r.returncode
    print((r.stdout or "").strip())

    # 3) generate — proyección state.db → docs/
    print("[3/3] generate: proyectando state.db → docs/ ...", flush=True)
    r = _run(["scripts/generate.py"])
    if r.returncode != 0:
        print(r.stdout or "", r.stderr or "")
        return r.returncode
    print((r.stdout or "").strip())

    print("\nPipeline OK: estado → trazabilidad → docs (fuente de verdad coherente).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
