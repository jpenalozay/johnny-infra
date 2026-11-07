#!/usr/bin/env python3
"""test_seguridad_final.py — regresiones de los fallos del décimo hombre FINAL (gpt-5.4).

1. CRÍTICO: memoria.agregar_hecho() permitía overwrite cross-tenant por colisión global de ref.
   Ahora debe RAISE si el ref ya existe en OTRO project/área.
2. MEDIO: memoria.resolve_topic_binding() era SECURITY DEFINER sin validar session_user (fuga de
   metadata). Ahora un rol no-root solo ve bindings de su scope.
3. MEDIO: cli.link() usaba SQL dinámico sin whitelist. Ahora rechaza tablas/columnas no permitidas.
"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import cli as cli_mod
import conversacion
import memoria

ADMIN = memoria.ADMIN_CONN


def _root_conn():
    role = "memoria_yony"
    pw = memoria._role_passwords()[role]
    return psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True)


def _emp_mkt_conn():
    role = "memoria_emp_mkt"
    pw = memoria._role_passwords()[role]
    return psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True)


class TestCrossTenantOverwrite(unittest.TestCase):
    def test_agregar_hecho_no_overwrite_cross_tenant(self):
        """Un ref ya existente en OTRO project/área no puede ser sobrescrito (fail-closed)."""
        ref = f"ref-x-{uuid.uuid4().hex[:8]}"
        # root crea el hecho en project A
        memoria.extraer_hecho("yony", ref, "hecho", "general", "johnny-engineering", "contenido-A")
        # intentar escribir el MISMO ref en OTRO project debe RAISE (cross-tenant)
        with self.assertRaises(Exception):
            memoria.extraer_hecho("yony", ref, "hecho", "general", "otro-proyecto", "contenido-B")
        # el contenido original debe permanecer intacto
        with psycopg.connect(ADMIN, autocommit=True) as c:
            row = c.execute("SELECT contenido, project_id FROM memoria.entidades WHERE ref=%s",
                            (ref,)).fetchone()
        self.assertIsNotNone(row, "el hecho original debe seguir existiendo")
        self.assertEqual(row[0], "contenido-A", "el overwrite cross-tenant no debe cambiar el contenido")
        self.assertEqual(row[1], "johnny-engineering")


class TestResolveBindingScope(unittest.TestCase):
    def test_resolve_topic_binding_no_root_no_leak(self):
        """Un rol no-root no debe leer el binding (project_id/area_id/enabled) de otro scope."""
        chat = -abs(int(uuid.uuid4().hex[:15], 16))
        tid = abs(int(uuid.uuid4().hex[:15], 16))
        # root crea el binding bajo project='telegram', area='tg-...' (fuera del scope de emp-mkt)
        conversacion.ensure_topic_binding(chat, tid, "Privado")
        with _emp_mkt_conn() as c:
            r = c.execute("SELECT * FROM memoria.resolve_topic_binding(%s, %s)",
                          (chat, tid)).fetchone()
        self.assertIsNone(r, "un rol no-root no debe ver bindings de otro scope (fuga de metadata)")


class TestLinkWhitelist(unittest.TestCase):
    def test_link_rechaza_tabla_no_permitida(self):
        """cli.link() rechaza tablas/columnas fuera de la whitelist (sin SQL dinámico arbitrario)."""
        import cli as cli_mod_local
        with self.assertRaises(SystemExit):
            cli_mod_local.link("R1", "tabla_maligna; DROP TABLE requisitos", "col", "x")


if __name__ == "__main__":
    unittest.main(verbosity=2)
