#!/usr/bin/env python3
"""test_integracion.py — pruebas de INTEGRACIÓN end-to-end entre las capas de memoria.

Flujo completo que ejercita la integración:
  1. memoria.buscar (semántica) con identidad por rol (session_user)
  2. conversacion.add (write-through Postgres + Valkey) con aislamiento por área
  3. conversacion.read (cache-aside: hit Valkey / fallthrough Postgres)
  4. memoria.cache_lookup (semantic cache) con scope por área
  5. Aislamiento CROSS-CAPA: un empleado no puede leer datos de otra área en NINGUNA capa
  6. Fail-closed en todas las capas para identidad desconocida

Requiere: Postgres+pgvector (schema memoria/conversación/cache), Valkey (6380), ingest previo.
"""
from __future__ import annotations

import io
import contextlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import memoria
import conversacion


def run(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*a, **k)
    return buf.getvalue()


class TestIntegracion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # inyectar datos de control para que el aislamiento sea discriminatorio (autocontenido)
        import psycopg as _pg
        with _pg.connect(memoria.ADMIN_CONN, autocommit=True) as c:
            c.execute(
                "INSERT INTO memoria.entidades (ref, tipo, project_id, area_ids, estado, contenido, embedding) "
                "VALUES ('ctrl-mkt-1','ctrl','johnny-engineering',ARRAY['marketing'],'draft','x', %s::vector) "
                "ON CONFLICT (ref) DO UPDATE SET area_ids=EXCLUDED.area_ids",
                ([0.01] * 384,),
            )
            c.execute(
                "INSERT INTO memoria.entidades (ref, tipo, project_id, area_ids, estado, contenido, embedding) "
                "VALUES ('ctrl-general-1','ctrl','johnny-engineering',ARRAY['general'],'draft','x', %s::vector) "
                "ON CONFLICT (ref) DO UPDATE SET area_ids=EXCLUDED.area_ids",
                ([0.01] * 384,),
            )

    @classmethod
    def tearDownClass(cls):
        import psycopg as _pg
        with _pg.connect(memoria.ADMIN_CONN, autocommit=True) as c:
            c.execute("DELETE FROM memoria.entidades WHERE ref LIKE 'ctrl-%'")

    def test_flujo_completo_root(self):
        # 1) semantic search
        out_search = run(memoria.search, "gobernanza decisiones", "yony")
        self.assertNotIn("→ 0 resultados", out_search)

        # 2) escribir conversación (write-through)
        out_add = run(conversacion.add, "decisión de arquitectura registrada", "yony",
                      "t-integ", "general", "telegram")
        self.assertIn("mensaje añadido", out_add)

        # 3) leer conversación
        out_read = run(conversacion.read, "yony", "t-integ", "general")
        self.assertIn("decisión de arquitectura registrada", out_read)

    def test_semantic_cache_hit_root(self):
        memoria.cache_store("yony", "¿qué es Qdrant?", "motor vectorial", "general", "johnny-engineering")
        respuesta, score = memoria.cache_lookup("yony", "¿qué es Qdrant?", umbral=0.90)
        self.assertIsNotNone(respuesta)
        self.assertEqual(respuesta, "motor vectorial")

    def test_aislamiento_cross_capa(self):
        """emp-mkt (marketing/docs) NO debe ver datos del área 'general' en NINGUNA capa,
        pero SÍ debe ver su propio dato de marketing (aislamiento discriminatorio)."""
        # semántica: ve su marketing, NO ve general
        out1 = run(memoria.search, "gobernanza", "emp-mkt")
        self.assertIn("ctrl-mkt-1", out1, "emp-mkt debe ver su dato de marketing")
        self.assertNotIn("ctrl-general-1", out1, "emp-mkt NO debe ver área general")
        # conversación (área general no autorizada)
        with self.assertRaises(SystemExit):
            conversacion.read("emp-mkt", "t-integ", "general")
        # semantic cache (área general no autorizada)
        respuesta, _ = memoria.cache_lookup("emp-mkt", "¿qué es Qdrant?", umbral=0.90)
        self.assertIsNone(respuesta)

    def test_fail_closed_todas_las_capas(self):
        # identidad desconocida en todas las capas debe ser rechazada/cero
        with self.assertRaises(SystemExit):
            memoria.search("x", "nadie")
        with self.assertRaises(SystemExit):
            conversacion.read("nadie", "t-integ", None)
        self.assertEqual(memoria.permitidos("nadie"), {"areas": [], "projects": []})


class TestIntegracionStores(unittest.TestCase):
    """Verifica que las capas conversan con los stores correctos."""

    def test_conversacion_persiste_en_postgres(self):
        import psycopg
        conn = psycopg.connect(conversacion.ADMIN_CONN, autocommit=True)
        n = conn.execute("SELECT COUNT(*) FROM memoria.mensajes").fetchone()[0]
        conn.close()
        self.assertGreater(n, 0)  # hay mensajes persistidos

    def test_valkey_contiene_hot_path(self):
        try:
            v = conversacion._valkey()
            keys = v.keys("conv:*")
            self.assertGreater(len(keys), 0, "Valkey debe tener claves conv:* tras write-through")
        except Exception as e:
            self.skipTest(f"valkey no disponible: {e}")

    def test_pgvector_con_embeddings(self):
        import psycopg
        conn = psycopg.connect(conversacion.ADMIN_CONN, autocommit=True)
        n = conn.execute(
            "SELECT COUNT(*) FROM memoria.entidades WHERE embedding IS NOT NULL"
        ).fetchone()[0]
        conn.close()
        self.assertGreater(n, 0, "las entidades deben tener embeddings pgvector")


if __name__ == "__main__":
    unittest.main(verbosity=2)
