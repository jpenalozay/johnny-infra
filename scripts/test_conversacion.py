#!/usr/bin/env python3
"""test_conversacion.py — pruebas del historial de conversación (ADR-0014, session_user).

Verifica write-through + cache-aside + aislamiento por rol (sin spoofing).
"""
from __future__ import annotations

import io
import contextlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import conversacion


class TestPermisos(unittest.TestCase):
    def test_root_ve_todo(self):
        self.assertIn("*", conversacion._permitidos("yony")["areas"])

    def test_empleado_area_acotada(self):
        self.assertEqual(set(conversacion._permitidos("emp-mkt")["areas"]), {"marketing", "docs"})

    def test_fail_closed_desconocido(self):
        self.assertEqual(conversacion._permitidos("nadie"), {"areas": [], "projects": []})

    def test_get_area_root(self):
        self.assertEqual(conversacion._get_area("yony", None), "general")

    def test_get_area_empleado_rechaza_area_ajena(self):
        with self.assertRaises(SystemExit):
            conversacion._get_area("emp-mkt", "general")


class TestConversacion(unittest.TestCase):
    def test_add_y_read_roundtrip(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            conversacion.add("mensaje de prueba unitaria", "yony", "t-test2", "general", "telegram")
        self.assertIn("mensaje añadido", buf.getvalue())

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            conversacion.read("yony", "t-test2", "general")
        self.assertIn("mensaje de prueba unitaria", buf2.getvalue())

    def test_empleado_no_lee_area_ajena(self):
        with self.assertRaises(SystemExit):
            conversacion.read("emp-mkt", "t-test2", "general")


if __name__ == "__main__":
    unittest.main(verbosity=2)
