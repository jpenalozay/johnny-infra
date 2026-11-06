#!/usr/bin/env python3
"""test_cli_ext.py — pruebas exhaustivas del CLI único de escritura (cli.py).

Cubre: transiciones legales/ilegales completas, invariantes (approved→diseño,
satisfied→test), link/link_adr, estados inválidos, requisitos inexistentes.
Usa BD temporal (no toca state.db real).
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import cli as cli_mod


class CliBase(unittest.TestCase):
    def setUp(self):
        self._orig_db = cli_mod.DB
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        cli_mod.DB = Path(self._tmp.name)
        # poblar schema
        c = sqlite3.connect(self._tmp.name)
        c.executescript((ROOT / "scripts" / "state_schema.sql").read_text(encoding="utf-8"))
        c.commit(); c.close()

    def tearDown(self):
        cli_mod.DB = self._orig_db
        for suffix in ("", "-wal", "-shm"):
            Path(self._tmp.name + suffix).unlink(missing_ok=True)

    def _insert_req(self, rid, estado="draft"):
        c = sqlite3.connect(self._tmp.name)
        c.execute("INSERT INTO requisitos(id,dominio,estado,descripcion) VALUES(?,?,?,?)",
                  (rid, "TEST", estado, "x"))
        c.commit(); c.close()

    def _insert_adr(self, aid="ADR-0001", status="accepted"):
        c = sqlite3.connect(self._tmp.name)
        c.execute("INSERT INTO adrs(id,titulo,contenido,status) VALUES(?,?,?,?)",
                  (aid, "t", "c", status))
        c.commit(); c.close()

    def _estado(self, rid):
        c = sqlite3.connect(self._tmp.name)
        e = c.execute("SELECT estado FROM requisitos WHERE id=?", (rid,)).fetchone()
        c.close()
        return e[0] if e else None


class TestTransicionesLegales(CliBase):
    def test_draft_a_approved_con_diseno(self):
        self._insert_req("R1", "draft")
        cli_mod.link("R1", "requisito_diseno", "componente", "C1")
        cli_mod.req_set("R1", "approved")
        self.assertEqual(self._estado("R1"), "approved")

    def test_draft_a_deprecated(self):
        self._insert_req("R1", "draft")
        cli_mod.req_set("R1", "deprecated")
        self.assertEqual(self._estado("R1"), "deprecated")

    def test_draft_a_draft(self):
        self._insert_req("R1", "draft")
        cli_mod.req_set("R1", "draft")
        self.assertEqual(self._estado("R1"), "draft")

    def test_approved_a_satisfied_con_test(self):
        self._insert_req("R1", "draft")
        cli_mod.link("R1", "requisito_diseno", "componente", "C1")
        cli_mod.req_set("R1", "approved")
        cli_mod.link("R1", "requisito_test", "test_ref", "T1")
        cli_mod.req_set("R1", "satisfied")
        self.assertEqual(self._estado("R1"), "satisfied")

    def test_approved_a_draft(self):
        self._insert_req("R1", "draft")
        cli_mod.link("R1", "requisito_diseno", "componente", "C1")
        cli_mod.req_set("R1", "approved")
        cli_mod.req_set("R1", "draft")
        self.assertEqual(self._estado("R1"), "draft")

    def test_satisfied_a_draft(self):
        self._insert_req("R1", "draft")
        cli_mod.link("R1", "requisito_diseno", "componente", "C1")
        cli_mod.req_set("R1", "approved")
        cli_mod.link("R1", "requisito_test", "test_ref", "T1")
        cli_mod.req_set("R1", "satisfied")
        cli_mod.req_set("R1", "draft")
        self.assertEqual(self._estado("R1"), "draft")

    def test_deprecated_a_draft(self):
        self._insert_req("R1", "deprecated")
        cli_mod.req_set("R1", "draft")
        self.assertEqual(self._estado("R1"), "draft")


class TestTransicionesIlegales(CliBase):
    def test_draft_a_satisfied_ilegal(self):
        self._insert_req("R1", "draft")
        with self.assertRaises(SystemExit):
            cli_mod.req_set("R1", "satisfied")
        self.assertEqual(self._estado("R1"), "draft")

    def test_deprecated_a_approved_ilegal(self):
        self._insert_req("R1", "deprecated")
        with self.assertRaises(SystemExit):
            cli_mod.req_set("R1", "approved")
        self.assertEqual(self._estado("R1"), "deprecated")

    def test_deprecated_a_satisfied_ilegal(self):
        self._insert_req("R1", "deprecated")
        with self.assertRaises(SystemExit):
            cli_mod.req_set("R1", "satisfied")
        self.assertEqual(self._estado("R1"), "deprecated")

    def test_estado_invalido(self):
        self._insert_req("R1", "draft")
        with self.assertRaises(SystemExit):
            cli_mod.req_set("R1", "no-existe")

    def test_requisito_inexistente(self):
        with self.assertRaises(SystemExit):
            cli_mod.req_set("NO-EXISTE", "draft")


class TestInvariantes(CliBase):
    def test_approved_sin_diseno_rechazado(self):
        self._insert_req("R1", "draft")
        with self.assertRaises(SystemExit):
            cli_mod.req_set("R1", "approved")
        self.assertEqual(self._estado("R1"), "draft")

    def test_satisfied_sin_test_rechazado(self):
        self._insert_req("R1", "draft")
        cli_mod.link("R1", "requisito_diseno", "componente", "C1")
        cli_mod.req_set("R1", "approved")
        with self.assertRaises(SystemExit):
            cli_mod.req_set("R1", "satisfied")
        self.assertEqual(self._estado("R1"), "approved")


class TestLinks(CliBase):
    def test_link_diseno(self):
        self._insert_req("R1")
        cli_mod.link("R1", "requisito_diseno", "componente", "C1")
        c = sqlite3.connect(self._tmp.name)
        n = c.execute("SELECT COUNT(*) FROM requisito_diseno WHERE requisito_id='R1'").fetchone()[0]
        c.close()
        self.assertEqual(n, 1)

    def test_link_test(self):
        self._insert_req("R1")
        cli_mod.link("R1", "requisito_test", "test_ref", "T1")
        c = sqlite3.connect(self._tmp.name)
        n = c.execute("SELECT COUNT(*) FROM requisito_test WHERE requisito_id='R1'").fetchone()[0]
        c.close()
        self.assertEqual(n, 1)

    def test_link_adr(self):
        self._insert_req("R1")
        self._insert_adr("ADR-0001")
        cli_mod.link_adr("R1", "ADR-0001")
        c = sqlite3.connect(self._tmp.name)
        n = c.execute("SELECT COUNT(*) FROM requisito_adr WHERE requisito_id='R1'").fetchone()[0]
        adr = c.execute("SELECT adr_id FROM requisitos WHERE id='R1'").fetchone()[0]
        c.close()
        self.assertEqual(n, 1)
        self.assertEqual(adr, "ADR-0001")

    def test_link_adr_inexistente_rechazado(self):
        self._insert_req("R1")
        with self.assertRaises(SystemExit):
            cli_mod.link_adr("R1", "ADR-9999")

    def test_link_requisito_inexistente_rechazado(self):
        with self.assertRaises(SystemExit):
            cli_mod.link("NO-EXISTE", "requisito_diseno", "componente", "C1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
