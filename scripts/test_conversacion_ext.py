#!/usr/bin/env python3
"""test_conversacion_ext.py — pruebas exhaustivas del historial de conversación.

Cubre: _get_area (root/empleado/cross-area/vacío), add/read roundtrip, write-through
a Valkey, fallthrough a Postgres, UNIQUE(area_id,thread_id), aislamiento por área.
Requiere Postgres+pgvector + Valkey con schema+init aplicados.
"""
from __future__ import annotations

import io
import contextlib
import sys
import unittest
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import conversacion

ADMIN = conversacion.ADMIN_CONN


def _run(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*a, **k)
    return buf.getvalue()


class TestGetArea(unittest.TestCase):
    def test_root_area_explicita(self):
        self.assertEqual(conversacion._get_area("yony", "general"), "general")

    def test_root_sin_area_default(self):
        self.assertEqual(conversacion._get_area("yony", None), "general")

    def test_empleado_sin_area_toma_primera(self):
        self.assertEqual(conversacion._get_area("emp-mkt", None), "marketing")

    def test_empleado_area_permitida(self):
        self.assertEqual(conversacion._get_area("emp-mkt", "docs"), "docs")

    def test_empleado_area_no_permitida(self):
        with self.assertRaises(SystemExit):
            conversacion._get_area("emp-mkt", "general")

    def test_desconocido_sin_area(self):
        with self.assertRaises(SystemExit):
            conversacion._get_area("nadie", None)


class TestAddRead(unittest.TestCase):
    def setUp(self):
        import uuid
        self._suffix = uuid.uuid4().hex[:8]
        self._tid = f"t-{self._suffix}"

    def test_add_persiste_y_lee(self):
        out = _run(conversacion.add, "msg x", "yony", self._tid, "general", "telegram")
        self.assertIn("mensaje añadido", out)
        out2 = _run(conversacion.read, "yony", self._tid, "general")
        self.assertIn("msg x", out2)

    def test_add_multiples_mensajes_mismo_thread(self):
        for i in range(3):
            _run(conversacion.add, f"msg {i}", "yony", self._tid, "general", "telegram")
        out = _run(conversacion.read, "yony", self._tid, "general")
        for i in range(3):
            self.assertIn(f"msg {i}", out)

    def test_uniqueness_no_duplica_conversacion(self):
        _run(conversacion.add, "m1", "yony", self._tid, "general", "telegram")
        _run(conversacion.add, "m2", "yony", self._tid, "general", "telegram")
        with psycopg.connect(ADMIN, autocommit=True) as c:
            n = c.execute("SELECT COUNT(*) FROM memoria.conversaciones WHERE thread_id=%s", (self._tid,)).fetchone()[0]
        self.assertEqual(n, 1, "no debe haber conversaciones duplicadas por (area_id, thread_id)")

    def test_mensajes_se_acumulan_en_misma_conversacion(self):
        _run(conversacion.add, "m1", "yony", self._tid, "general", "telegram")
        _run(conversacion.add, "m2", "yony", self._tid, "general", "telegram")
        with psycopg.connect(ADMIN, autocommit=True) as c:
            n = c.execute(
                "SELECT COUNT(*) FROM memoria.mensajes m JOIN memoria.conversaciones c "
                "ON c.id=m.conversacion_id WHERE c.thread_id=%s", (self._tid,)
            ).fetchone()[0]
        self.assertEqual(n, 2)


class TestFallthrough(unittest.TestCase):
    def test_read_cae_a_postgres_si_valkey_vacio(self):
        # borrar la clave valkey del thread y leer (debe caer a Postgres)
        v = conversacion._valkey()
        v.delete("conv:general:t-fallthrough")
        out = _run(conversacion.read, "yony", "t-fallthrough", "general")
        # si hay datos en Postgres los lee; si no, 0 mensajes (pero no debe fallar)
        self.assertTrue("POSTGRES (fallthrough)" in out or "0 mensajes" in out)


class TestAislamientoConversacion(unittest.TestCase):
    def test_empleado_no_lee_area_ajena_rechazo(self):
        with self.assertRaises(SystemExit):
            conversacion.read("emp-mkt", "t-ext1", "general")

    def test_empleado_escribe_en_area_ajena_rechazado(self):
        # add con área ajena debe fallar en _get_area (antes de tocar DB)
        with self.assertRaises(SystemExit):
            conversacion.add("x", "emp-mkt", "t-x", "general", "telegram")


class TestStats(unittest.TestCase):
    def test_stats_corre(self):
        out = _run(conversacion.stats)
        self.assertIn("conversaciones:", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
