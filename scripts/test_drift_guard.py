#!/usr/bin/env python3
"""test_drift_guard.py — prueba que el guard de drift detecta desalineación código↔docs.

Regresión del bug de raíz: la documentación se desalineó silenciosamente porque no había
nada que comparara mapeo.py/state.db contra el repo real. Este test demuestra que ahora SÍ
se detecta (artefacto fantasma + ADR en disco sin state.db).
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import mapeo
import trace_db


class TestDriftGuard(unittest.TestCase):
    def test_todos_los_artefactos_del_mapeo_existen(self):
        """Sin drift inyectado, el mapeo no debe referenciar artefactos inexistentes."""
        viol = trace_db.check_drift_repo()
        fantasma = [v for v in viol if "artefacto inexistente" in v]
        self.assertEqual(fantasma, [], f"mapeo incluye artefactos fantasma: {fantasma}")

    def test_guard_detecta_artefacto_fantasma(self):
        """Un diseño referenciado que no existe en disco debe disparar el guard."""
        import re as _re
        orig = mapeo.MAPEO.get("REQ-FEAT-02", {}).get("tests", [])
        # inyectar temporalmente un test fantasma
        mapeo.MAPEO["REQ-FEAT-02"]["tests"] = list(orig) + ["test_NO_EXISTE.py"]
        try:
            viol = trace_db.check_drift_repo()
            self.assertTrue(any("test_NO_EXISTE.py" in v for v in viol),
                            "el guard debe detectar el artefacto fantasma")
        finally:
            mapeo.MAPEO["REQ-FEAT-02"]["tests"] = orig

    def test_adrs_en_disco_coinciden_con_state_db(self):
        """Cada ADR en docs/adr/ debe estar cargado en state.db (sin drift)."""
        viol = trace_db.check_drift_repo()
        drift_adr = [v for v in viol if "ADR-" in v and "state.db" in v.lower()]
        self.assertEqual(drift_adr, [], f"drift ADR↔state.db: {drift_adr}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
