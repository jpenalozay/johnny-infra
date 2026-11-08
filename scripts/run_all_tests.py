#!/usr/bin/env python3
"""run_all_tests.py — ejecuta TODA la suite de pruebas y reporta el total.

Cubre: gobernanza/auditoría, CLI, memoria semántica (scope), conversación, seguridad,
e integración cross-capa. Requiere Postgres+pgvector + Valkey con schema+init+ingest.

Uso:
    python3 scripts/run_all_tests.py           # usa el python del sistema (gobernanza)
    # o con el venv de qdrant para los tests que necesitan psycopg/fastembed/redis:
    /home/jlpy/johnny/qdrant-venv/bin/python scripts/run_all_tests.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _cargar_env() -> None:
    """Carga scripts/memoria.env en os.environ para que las suites Postgres no fallen sin source.

    (El runner debe ser autocontenido: materializa el prerequisito de credenciales.)
    """
    env_file = ROOT / "memoria.env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

# (archivo, usa_venv) — los de gobernanza corren con python del sistema; el resto con el venv
SUITES = [
    ("test_scripts.py", False),
    ("test_audit_ext.py", False),
    ("test_cli_ext.py", False),
    ("test_docs_pipeline.py", False),
    ("test_drift_guard.py", False),
    ("test_memoria.py", True),
    ("test_memoria_scope.py", True),
    ("test_conversacion.py", True),
    ("test_conversacion_ext.py", True),
    ("test_seguridad_ext.py", True),
    ("test_endurecimiento_ext.py", True),
    ("test_regresiones_fix.py", True),
    ("test_telegram_topics.py", True),
    ("test_seguridad_final.py", True),
    ("test_gateway_memoria.py", True),
    ("test_memoria_sota.py", True),
    ("test_integracion_cross_capa_cierre.py", True),
    ("test_integracion.py", True),
]

VENV_PY = "/home/jlpy/johnny/qdrant-venv/bin/python"


def main() -> int:
    _cargar_env()  # materializa credenciales para las suites Postgres/Valkey
    total = 0
    failures = 0
    for name, venv in SUITES:
        py = VENV_PY if venv else sys.executable
        r = subprocess.run([py, str(ROOT / name)], capture_output=True, text=True)
        tail = (r.stdout + r.stderr)
        ran = None
        ok = "OK" in tail and "FAILED" not in tail
        for line in tail.splitlines():
            if line.startswith("Ran "):
                ran = int(line.split()[1])
        status = "OK" if ok else "FAILED"
        print(f"{name}: {ran} tests {status}")
        if ran:
            total += ran
        if not ok:
            failures += 1
            print(tail[-800:])
    print(f"\nTOTAL: {total} tests | archivos con fallo: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
