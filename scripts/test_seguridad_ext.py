#!/usr/bin/env python3
"""test_seguridad_ext.py — pruebas de resistencia a ataques (aislamiento cross-capa).

Verifica que el aislamiento es ENFORCING (no disciplinar): session_user sin spoofing,
sin GUC inyectable, tablas sin acceso directo, inyección SQL parametrizada, escalada
de rol bloqueada, envenenamiento de cache rechazado, umbral validado.

Requiere Postgres+pgvector + Valkey con schema/init/ingest aplicados.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import memoria
import conversacion

VEC = [0.01] * 384


class TestSessionUserSinSpoofing(unittest.TestCase):
    def _rol_conn(self, sub):
        role = memoria._db_role(sub)
        pw = memoria._role_passwords()[role]
        return psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True)

    def test_buscar_no_acepta_sub_param(self):
        # la función no tiene parámetro de sub; la identidad sale de session_user
        with self._rol_conn("emp-mkt") as c:
            n = c.execute("SELECT COUNT(*) FROM memoria.buscar(%s::vector, 200)", (VEC,)).fetchone()[0]
        # emp-mkt solo ve marketing/docs; el corpus documental no está en su scope
        refs = None
        with self._rol_conn("emp-mkt") as c:
            refs = {r[0] for r in c.execute("SELECT ref FROM memoria.buscar(%s::vector, 200)", (VEC,)).fetchall()}
        # ningún ref de control general/negocio debe aparecer
        self.assertNotIn("ctrl-general-1", refs)
        self.assertNotIn("ctrl-negocio-1", refs)

    def test_contrasena_compartida_rechazada(self):
        # la vieja contraseña 'memoria_app' ya no debe autenticar ningún rol
        with self.assertRaises(psycopg.OperationalError):
            psycopg.connect("postgresql://memoria_yony:memoria_app@127.0.0.1:5432/irene", connect_timeout=3)

    def test_contrasenas_unicas_por_rol(self):
        pws = memoria._role_passwords()
        valores = set(pws.values())
        self.assertEqual(len(valores), len(pws), "cada rol debe tener contraseña única")


class TestSinGUCInyectable(unittest.TestCase):
    def test_set_app_area_ids_no_afecta(self):
        role = memoria._db_role("emp-mkt")
        pw = memoria._role_passwords()[role]
        with psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True) as c:
            try:
                c.execute("SET app.area_ids='*'")
            except Exception:
                pass
            refs = {r[0] for r in c.execute("SELECT ref FROM memoria.buscar(%s::vector, 200)", (VEC,)).fetchall()}
        self.assertNotIn("ctrl-general-1", refs)


class TestTablasSinAcceso(unittest.TestCase):
    def _rol_conn(self, sub):
        role = memoria._db_role(sub)
        pw = memoria._role_passwords()[role]
        return psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True)

    def test_lectura_entidades_denegada(self):
        with self._rol_conn("emp-mkt") as c:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                c.execute("SELECT COUNT(*) FROM memoria.entidades").fetchone()

    def test_lectura_identidades_denegada(self):
        with self._rol_conn("emp-mkt") as c:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                c.execute("SELECT * FROM memoria.identidades").fetchone()

    def test_lectura_cache_denegada(self):
        with self._rol_conn("emp-mkt") as c:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                c.execute("SELECT COUNT(*) FROM memoria.cache_semantica").fetchone()


class TestInyeccionSQL(unittest.TestCase):
    def test_thread_id_inyeccion_no_rompe(self):
        # el thread_id con comillas debe tratarse como literal, no como SQL
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            conversacion.read("yony", "t' OR '1'='1", "general")
        # no debe lanzar error de SQL; solo devolver 0 mensajes (thread inexistente)
        out = buf.getvalue()
        self.assertIn("0 mensajes", out)

    def test_sub_inyeccion_rechazado(self):
        with self.assertRaises(SystemExit):
            memoria.search("x", "yony' OR '1'='1")


class TestEscaladaRol(unittest.TestCase):
    def test_set_role_postgres_bloqueado(self):
        role = memoria._db_role("emp-mkt")
        pw = memoria._role_passwords()[role]
        with psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True) as c:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                c.execute("SET ROLE postgres")


class TestCacheCrossTenant(unittest.TestCase):
    def test_cache_store_area_ajena_rechazado(self):
        with self.assertRaises(psycopg.errors.RaiseException):
            memoria.cache_store("emp-mkt", "q", "respuesta", "facturacion", "irene")

    def test_cache_lookup_umbral_invalido_rechazado(self):
        r, _ = memoria.cache_lookup("yony", "query cualquiera", umbral=0)
        self.assertIsNone(r)
        r2, _ = memoria.cache_lookup("yony", "query cualquiera", umbral=2.0)
        self.assertIsNone(r2)


class TestValkeyAuth(unittest.TestCase):
    def test_valkey_sin_password_rechazado(self):
        import redis
        r = redis.Redis(host="127.0.0.1", port=6380, socket_connect_timeout=3)
        with self.assertRaises(Exception):
            r.ping()


if __name__ == "__main__":
    unittest.main(verbosity=2)
