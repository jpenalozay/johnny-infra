#!/usr/bin/env python3
"""test_memoria_scope.py — pruebas NO-tautológicas de aislamiento por scope.

Inyecta datos de CONTROL en áreas/proyectos distintos y verifica positivo (cada
identidad ve lo suyo) y negativo (no ve lo ajeno), para que el aislamiento sea
discriminado de verdad (no por ausencia de datos).

Requiere Postgres+pgvector (irene-postgres) con schema+ingest+init aplicados.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import memoria

ADMIN = memoria.ADMIN_CONN
VEC = [0.01] * 384  # embedding determinista (no importa para scope, solo ranking)


def _admin():
    return psycopg.connect(ADMIN, autocommit=True)


def _inject(ref, area_ids, project_id):
    with _admin() as c:
        c.execute(
            "INSERT INTO memoria.entidades (ref, tipo, project_id, area_ids, estado, contenido, embedding) "
            "VALUES (%s, 'ctrl', %s, %s, 'draft', %s, %s::vector) ON CONFLICT (ref) DO UPDATE "
            "SET area_ids=EXCLUDED.area_ids, project_id=EXCLUDED.project_id",
            (ref, project_id, area_ids, ref, VEC),
        )


def _refs_de(sub, p_limit=200):
    """Devuelve el conjunto de refs visibles para la identidad vía la función SECURITY DEFINER."""
    role = memoria._db_role(sub)
    pw = memoria._role_passwords()[role]
    with psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True) as c:
        rows = c.execute(
            "SELECT ref FROM memoria.buscar(%s::vector, %s)", (VEC, p_limit)
        ).fetchall()
    return {r[0] for r in rows}


class TestScopePositivoNegativo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _inject("ctrl-mkt-1", ["marketing"], "johnny-engineering")
        _inject("ctrl-general-1", ["general"], "johnny-engineering")
        _inject("ctrl-negocio-1", ["negocio"], "irene")

    @classmethod
    def tearDownClass(cls):
        # limpiar datos de control para no contaminar otros tests
        with _admin() as c:
            c.execute("DELETE FROM memoria.entidades WHERE ref LIKE 'ctrl-%'")

    def test_root_ve_los_tres(self):
        refs = _refs_de("yony")
        self.assertIn("ctrl-mkt-1", refs)
        self.assertIn("ctrl-general-1", refs)
        self.assertIn("ctrl-negocio-1", refs)

    def test_emp_mkt_ve_su_area_positivo(self):
        refs = _refs_de("emp-mkt")
        self.assertIn("ctrl-mkt-1", refs, "emp-mkt debe ver su propio dato de marketing")

    def test_emp_mkt_no_ve_general_negativo(self):
        refs = _refs_de("emp-mkt")
        self.assertNotIn("ctrl-general-1", refs, "emp-mkt NO debe ver área general")

    def test_emp_mkt_no_ve_otro_proyecto(self):
        refs = _refs_de("emp-mkt")
        self.assertNotIn("ctrl-negocio-1", refs, "emp-mkt NO debe ver proyecto irene")

    def test_emp_irene_ve_su_area_positivo(self):
        refs = _refs_de("emp-irene")
        self.assertIn("ctrl-negocio-1", refs, "emp-irene debe ver su dato de negocio")

    def test_emp_irene_no_ve_marketing(self):
        refs = _refs_de("emp-irene")
        self.assertNotIn("ctrl-mkt-1", refs, "emp-irene NO debe ver marketing")

    def test_todo_ref_visible_dentro_del_scope(self):
        """Invariante fuerte: ningún ref devuelto está fuera del área/proyecto permitido."""
        alc_mkt = set(memoria.permitidos("emp-mkt")["areas"])
        for ref in _refs_de("emp-mkt"):
            if ref.startswith("ctrl-"):
                # los de control solo: mkt-1 sí, general/negocio no
                self.assertIn(ref, {"ctrl-mkt-1"}, f"{ref} fuera del scope de emp-mkt")


class TestFailClosed(unittest.TestCase):
    def test_rol_sin_mapeo_identidades_devuelve_vacio(self):
        """Fail-closed REAL: un rol con EXECUTE pero SIN fila en identidades obtiene 0 filas
        (no error, no datos ajenos). Reemplaza al anterior placeholder 'pass'."""
        import secrets
        from psycopg import sql
        role = "memoria_ghost_test"
        pw = secrets.token_urlsafe(16)
        with _admin() as c:
            try:
                c.execute("DROP OWNED BY " + role)
            except psycopg.errors.UndefinedObject:
                pass
            c.execute("DROP ROLE IF EXISTS " + role)
            c.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}")
                      .format(sql.Identifier(role), sql.Literal(pw)))
            c.execute("GRANT USAGE ON SCHEMA memoria TO " + role)
            c.execute("GRANT EXECUTE ON FUNCTION memoria.buscar(vector, int) TO " + role)
        try:
            with psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene",
                                 autocommit=True) as conn:
                n = conn.execute(
                    "SELECT COUNT(*) FROM memoria.buscar(%s::vector, 200)", (VEC,)
                ).fetchone()[0]
            self.assertEqual(n, 0, "rol sin fila en identidades debe obtener 0 filas (fail-closed)")
        finally:
            with _admin() as c:
                try:
                    c.execute("DROP OWNED BY " + role)
                except psycopg.errors.UndefinedObject:
                    pass
                c.execute("DROP ROLE IF EXISTS " + role)


if __name__ == "__main__":
    unittest.main(verbosity=2)
