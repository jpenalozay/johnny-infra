#!/usr/bin/env python3
"""test_scripts.py — pruebas de lo implementado en scripts/ (audit, trace, notify).

Ejecutar: python3 scripts/test_scripts.py
Usa unittest (stdlib), sin dependencias externas.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import audit  # noqa: E402
import trace  # noqa: E402


class TestAudit(unittest.TestCase):
    def setUp(self):
        # usar una BD temporal para no ensuciar trace.db real
        self._orig_db = audit.DB
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        audit.DB = Path(self._tmp.name)

    def tearDown(self):
        audit.DB = self._orig_db
        Path(self._tmp.name).unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            Path(self._tmp.name + suffix).unlink(missing_ok=True)

    def test_append_and_verify(self):
        audit.append("tester", "create", "REQ", "REQ-X", "prueba")
        audit.append("tester", "update", "REQ", "REQ-X", "otra")
        ok, msg = audit.verify()
        self.assertTrue(ok, msg)

    def test_tamper_detected(self):
        import sqlite3
        audit.append("tester", "create", "REQ", "REQ-X", "prueba")
        # alterar un campo sin regenerar hash
        c = sqlite3.connect(self._tmp.name)
        c.execute("UPDATE events SET action='HACKED' WHERE id=1")
        c.commit()
        c.close()
        ok, msg = audit.verify()
        self.assertFalse(ok, "debería detectar manipulación")
        self.assertIn("no coincide", msg)


class TestTrace(unittest.TestCase):
    def test_collect_requisitos(self):
        contenido = {"01-requisitos/requisitos.md":
                     "- **REQ-SEC-01** — X. Origen SOL-001. (Must) `approved`\n"}
        reqs = trace.collect_requisitos(contenido)
        self.assertIn("REQ-SEC-01", reqs)
        self.assertEqual(reqs["REQ-SEC-01"]["state"], "approved")
        self.assertEqual(reqs["REQ-SEC-01"]["sol"], "SOL-001")

    def test_dangling_detection(self):
        # REQ-SEC-99 referenciado pero no definido (cumple el formato, no existe)
        contenido = {
            "01-requisitos/requisitos.md": "- **REQ-REAL-01** — X (Must) `draft`\n",
            "02-arquitectura/arquitectura.md": "afecta a REQ-SEC-99",
        }
        reqs = trace.collect_requisitos(contenido)
        known = set(reqs)
        dangling = []
        for rel, text in contenido.items():
            for m in trace.REQ_RE.finditer(text):
                if m.group(1) not in known:
                    dangling.append(m.group(1))
        self.assertIn("REQ-SEC-99", dangling)

    def test_estado_se_lee_solo_de_requisitos_md(self):
        """Regresión: la matriz generada NO debe pisar el estado de la fuente."""
        contenido = {
            "01-requisitos/requisitos.md": "- **REQ-SEC-01** — X (Must) `approved`\n",
            # matriz generada con el mismo REQ en estado draft (no debe ganar)
            "01-requisitos/trazabilidad.md": "| REQ-SEC-01 | SOL-001 | ADR-0001 | draft | - | - |\n",
        }
        reqs = trace.collect_requisitos(contenido)
        self.assertEqual(reqs["REQ-SEC-01"]["state"], "approved",
                         "el estado debe leerse SOLO de requisitos.md, no de la matriz generada")


class TestTraceBD(unittest.TestCase):
    """Trazabilidad contra state.db (no tautológico)."""

    def test_cli_rechaza_aprobar_sin_diseno(self):
        import sqlite3
        import tempfile
        import cli as cli_mod
        # usar BD temporal para no tocar state.db real
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        real_db = cli_mod.DB
        cli_mod.DB = Path(tmp.name)
        # poblar schema y un requisito draft
        c = sqlite3.connect(tmp.name)
        c.executescript((ROOT / "scripts" / "state_schema.sql").read_text(encoding="utf-8"))
        c.execute("INSERT INTO requisitos(id,dominio,estado,descripcion) VALUES('REQ-T-01','TEST','draft','x')")
        c.commit()
        c.close()
        # aprobar sin diseño debe fallar
        with self.assertRaises(SystemExit) as ctx:
            cli_mod.req_set("REQ-T-01", "approved")
        self.assertEqual(ctx.exception.code, 1)
        # verificar sigue draft
        c2 = sqlite3.connect(tmp.name)
        self.assertEqual(c2.execute("SELECT estado FROM requisitos WHERE id='REQ-T-01'").fetchone()[0], "draft")
        c2.close()
        cli_mod.DB = real_db
        for suffix in ("", "-wal", "-shm"):
            Path(tmp.name + suffix).unlink(missing_ok=True)


class TestDocsAgentSmoke(unittest.TestCase):
    """Verifica que los scripts corren sin error de importación/CLI."""

    def test_auth_cli_help(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "audit.py")],
                           capture_output=True, text=True)
        self.assertIn("uso:", r.stdout + r.stderr)

    def test_trace_cli_runs(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "trace.py")],
                           capture_output=True, text=True)
        self.assertIn("Validados", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
