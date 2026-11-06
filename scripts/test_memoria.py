#!/usr/bin/env python3
"""test_memoria.py — pruebas de la memoria unificada Postgres+pgvector (ADR-0012).

Verifica el aislamiento REAL vía función SECURITY DEFINER (sin GUC inyectable):
1. permitidos() resuelve alcance (root/*, empleado acotado, fail-closed).
2. La búsqueda vía memoria.buscar() aísla por rol: root ve todo, empleado no cruza área.
3. Resistencia al ataque: el cliente (memoria_app) NO puede leer tablas directamente
   (RLS current_user != postgres => 0) ni inyectar scope (no hay GUC).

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
        self.assertIn("*", alc["projects"])

    def test_empleado_area_acotada(self):
        alc = memoria.permitidos("emp-mkt")
        self.assertEqual(set(alc["areas"]), {"marketing", "docs"})

    def test_fail_closed_desconocido(self):
        self.assertEqual(memoria.permitidos("nadie"), {"areas": [], "projects": []})


class TestBusquedaRLS(unittest.TestCase):
    def _run(self, sub, texto):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            memoria.search(texto, sub)
        return buf.getvalue()

    def test_root_ve_resultados(self):
        out = self._run("yony", "gobernanza decisiones")
        self.assertNotIn("→ 0 resultados", out)

    def test_empleado_aislado_no_ve_fuera_de_area(self):
        # emp-mkt solo marketing/docs; el corpus johnny-engineering no tiene esos tags
        out = self._run("emp-mkt", "seguridad arquitectura")
        self.assertIn("→ 0 resultados", out)

    def test_desconocido_fail_closed(self):
        out = self._run("nadie", "seguridad")
        self.assertIn("→ 0 resultados", out)


class TestResistenciaAtaque(unittest.TestCase):
    """El cliente (memoria_app) no debe poder leer tablas ni inyectar scope."""

    def test_cliente_no_lee_tablas_directamente(self):
        import psycopg
        conn = psycopg.connect(memoria.PGCONN, autocommit=True)
        n = conn.execute("SELECT COUNT(*) FROM memoria.entidades").fetchone()[0]
        conn.close()
        # RLS: current_user (memoria_app) != postgres => 0 filas
        self.assertEqual(n, 0)

    def test_no_hay_guc_inyectable(self):
        # El intento de SET app.area_ids no debe cambiar nada (la policy no usa GUC)
        import psycopg
        conn = psycopg.connect(memoria.PGCONN, autocommit=True)
        try:
            conn.execute("SET app.area_ids='*'")
        except Exception:
            pass  # puede fallar (parámetro no definido) — igual no debe filtrar
        n = conn.execute("SELECT COUNT(*) FROM memoria.entidades").fetchone()[0]
        conn.close()
        self.assertEqual(n, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
