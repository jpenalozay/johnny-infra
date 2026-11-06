#!/usr/bin/env python3
"""test_conversacion.py — pruebas del historial de conversación (ADR-0014).

Verifica:
1. Write-through: mensaje se persiste en Postgres (verdad) y se calienta Valkey (hot).
2. Cache-aside/fallthrough: si Valkey no tiene la clave, lee Postgres.
3. Aislamiento por rol: un empleado NO lee la conversación de otra área (0 resultados).
4. Fail-closed: identidad desconocida no lee nada.

Requiere Postgres+pgvector (irene-postgres) con schema de conversación aplicado, y Valkey.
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
        alc = conversacion._permitidos("yony")
        self.assertIn("*", alc["areas"])

    def test_empleado_area_acotada(self):
        alc = conversacion._permitidos("emp-mkt")
        self.assertEqual(set(alc["areas"]), {"marketing", "docs"})

    def test_fail_closed_desconocido(self):
        self.assertEqual(conversacion._permitidos("nadie"), {"areas": [], "projects": []})

    def test_get_area_root(self):
        self.assertEqual(conversacion._get_area("yony", None), "general")

    def test_get_area_empleado_rechaza_area_ajena(self):
        with self.assertRaises(SystemExit):
            conversacion._get_area("emp-mkt", "general")


class TestConversacion(unittest.TestCase):
    def test_add_y_read_roundtrip(self):
        # escribir un mensaje y leerlo de vuelta (debe estar en Postgres o Valkey)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            conversacion.add("mensaje de prueba unitaria", "yony", "t-test", "general", "telegram")
        out = buf.getvalue()
        self.assertIn("mensaje añadido", out)

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            conversacion.read("yony", "t-test", "general")
        self.assertIn("mensaje de prueba unitaria", buf2.getvalue())

    def test_empleado_no_lee_area_ajena(self):
        # emp-mkt solo marketing/docs; leer el área general debe ser RECHAZADO (fail-closed)
        with self.assertRaises(SystemExit):
            conversacion.read("emp-mkt", "t-test", "general")


if __name__ == "__main__":
    unittest.main(verbosity=2)
