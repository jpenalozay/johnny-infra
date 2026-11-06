#!/usr/bin/env python3
"""test_memoria.py — pruebas de la memoria unificada Postgres+pgvector (ADR-0012).

Verifica:
1. permitidos() resoluelve alcance correcto (root/*, empleado por área).
2. _scope() produce el tuple correcto (root '*' vs área acotada).
3. Fail-closed: sub desconocido => {areas:[], projects:[]}.
4. Búsqueda con RLS: root ve todo, empleado acotado no ve fuera de su área.
5. Aislamiento entre tenants (emp-mkt no ve requisitos/arquitectura).

Requiere Postgres+pgvector corriendo (irene-postgres) y schema aplicado.
"""
from __future__ import annotations

import json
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
        self.assertEqual(alc["projects"], ["johnny-engineering"])

    def test_empleado_irene_no_ve_marketing(self):
        alc = memoria.permitidos("emp-irene")
        self.assertNotIn("marketing", alc["areas"])

    def test_fail_closed_desconocido(self):
        self.assertEqual(memoria.permitidos("nadie"), {"areas": [], "projects": []})

    def test_scope_root(self):
        self.assertEqual(memoria._scope("yony"), ("*", "*"))

    def test_scope_empleado(self):
        proj, areas = memoria._scope("emp-mkt")
        self.assertEqual(proj, "johnny-engineering")
        self.assertEqual(json.loads(areas), ["marketing", "docs"])


class TestRLS(unittest.TestCase):
    """Pruebas de aislamiento por rol contra Postgres real (requiere schema+ingest previos)."""

    def _resultados(self, sub, texto):
        # capturar salida de search() sin re-escribir; usamos el mismo path que el CLI
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            memoria.search(texto, sub, None, None)
        return buf.getvalue()

    def test_root_ve_resultados(self):
        out = self._resultados("yony", "gobernanza decisiones")
        self.assertIn("resultados", out)
        # root debe ver algo (el corpus tiene documentos)
        self.assertNotIn("→ 0 resultados", out)

    def test_empleado_sin_datos_de_su_area_no_ve_nada(self):
        # emp-mkt solo tiene marketing/docs; el corpus johnny-engineering no tiene esos tags
        out = self._resultados("emp-mkt", "seguridad arquitectura")
        self.assertIn("0 resultados", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
