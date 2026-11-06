#!/usr/bin/env python3
"""test_memoria.py — pruebas de la memoria unificada Postgres+pgvector (ADR-0012).

Verifica el aislamiento REAL vía session_user (rol de conexión), SIN spoofing:
1. permitidos() resuelve alcance (root/*, empleado acotado, fail-closed).
2. Búsqueda vía memoria.buscar() (session_user) aísla por rol.
3. Resistencia al ataque: cliente (rol de identidad) NO lee tablas directamente;
   la función no acepta parámetro de sub (session_user decide).

Requiere Postgres+pgvector (irene-postgres) con schema + ingest aplicados.
"""
from __future__ import annotations

import io
import contextlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import memoria


class TestControlAcceso(unittest.TestCase):
    def test_root_permiso_total(self):
        alc = memoria.permitidos("yony")
        self.assertIn("*", alc["areas"])

    def test_empleado_area_acotada(self):
        alc = memoria.permitidos("emp-mkt")
        self.assertEqual(set(alc["areas"]), {"marketing", "docs"})

    def test_fail_closed_desconocido(self):
        self.assertEqual(memoria.permitidos("nadie"), {"areas": [], "projects": []})


class TestBusquedaSessionUser(unittest.TestCase):
    def _run(self, sub, texto):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            memoria.search(texto, sub)
        return buf.getvalue()

    def test_root_ve_resultados(self):
        out = self._run("yony", "gobernanza decisiones")
        self.assertNotIn("→ 0 resultados", out)

    def test_empleado_aislado_no_ve_fuera_de_area(self):
        out = self._run("emp-mkt", "gobernanza arquitectura")
        # no debe ver ningún ref del corpus general/documental (no tautológico: verifica
        # refs específicos que SÍ existen en otras áreas)
        for bad in ["REQ-GOV-01", "REQ-SEC-01", "ADR-0000", "doc-3"]:
            self.assertNotIn(bad, out, f"emp-mkt no debe ver {bad}")

    def test_desconocido_fail_closed(self):
        with self.assertRaises(SystemExit):
            memoria.search("x", "nadie")


class TestSinSpoofing(unittest.TestCase):
    """El rol de conexión (session_user) decide el scope; no hay parámetro de sub en SQL."""

    def _pw(self):
        return memoria._role_passwords()["memoria_emp_mkt"]

    def test_funcion_no_acepta_sub_param(self):
        import psycopg
        conn = psycopg.connect(
            f"postgresql://memoria_emp_mkt:{self._pw()}@127.0.0.1:5432/irene",
            autocommit=True)
        n = conn.execute(
            "SELECT COUNT(*) FROM memoria.buscar(%s::vector, 50)",
            ([0.0] * 384,),
        ).fetchone()[0]
        conn.close()
        self.assertEqual(n, 0)  # emp-mkt no ve áreas fuera de marketing/docs

    def test_cliente_no_lee_tablas_directamente(self):
        import psycopg
        conn = psycopg.connect(
            f"postgresql://memoria_emp_mkt:{self._pw()}@127.0.0.1:5432/irene",
            autocommit=True)
        # el rol de identidad NO tiene SELECT sobre las tablas (solo EXECUTE en la función)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT COUNT(*) FROM memoria.entidades").fetchone()
        conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
