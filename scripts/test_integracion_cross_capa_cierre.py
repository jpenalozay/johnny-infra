#!/usr/bin/env python3
"""test_integracion_cross_capa_cierre.py — auditoría cross-capa de cierre.

Ejercita el flujo completo y el aislamiento por rol sobre:
- conversación (Postgres + Valkey)
- extracción sesión→hecho
- temporalidad / invalidación
- consolidación offline
- core memory
- búsqueda semántica
- semantic cache

Este archivo es una prueba de auditoría: si la plataforma estuviera cerrada, TODO debería pasar.
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
import uuid
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import conversacion
import memoria

ADMIN = memoria.ADMIN_CONN
PREFIX = "audit-cross-"


def _run(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*a, **k)
    return buf.getvalue()


def _admin():
    return psycopg.connect(ADMIN, autocommit=True)


def _uid(tag: str) -> str:
    return f"{PREFIX}{tag}-{uuid.uuid4().hex[:8]}"


class TestIntegracionCrossCapaCierre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.thread_mkt = _uid("thread-mkt")
        cls.thread_gen = _uid("thread-gen")
        cls.thread_irene = _uid("thread-irene")
        cls.q_mkt = _uid("q-mkt")
        cls.q_gen = _uid("q-gen")
        cls.q_irene = _uid("q-irene")
        cls.ref_mkt = _uid("fact-mkt")
        cls.ref_gen = _uid("fact-gen")
        cls.ref_irene = _uid("fact-irene")

        with _admin() as c:
            c.execute("DELETE FROM memoria.aristas WHERE metadata::text LIKE %s", (f"%{PREFIX}%",))
            c.execute("DELETE FROM memoria.chunks WHERE ref LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.entidades WHERE ref LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.core_memory WHERE bloque LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.cache_semantica WHERE query LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.mensajes WHERE contenido LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.conversaciones WHERE thread_id LIKE %s", (f"{PREFIX}%",))

        # Semántica / memoria por área-proyecto, usando el camino real de embeddings.
        memoria.extraer_hecho(
            "yony", cls.ref_mkt, "audit-iso", "marketing", "johnny-engineering",
            f"{PREFIX} dato marketing exclusivo"
        )
        memoria.extraer_hecho(
            "yony", cls.ref_gen, "audit-iso", "general", "johnny-engineering",
            f"{PREFIX} dato general exclusivo"
        )
        memoria.extraer_hecho(
            "yony", cls.ref_irene, "audit-iso", "requisitos", "irene",
            f"{PREFIX} dato irene exclusivo"
        )

        # Cache por scope.
        memoria.cache_store("yony", cls.q_mkt, "resp-marketing", "marketing", "johnny-engineering")
        memoria.cache_store("yony", cls.q_gen, "resp-general", "general", "johnny-engineering")
        memoria.cache_store("yony", cls.q_irene, "resp-irene", "requisitos", "irene")

        # Conversación en áreas de johnny-engineering por el camino real.
        conversacion.add(f"{PREFIX} mensaje marketing", "yony", cls.thread_mkt, "marketing", "telegram")
        conversacion.add(f"{PREFIX} mensaje general", "yony", cls.thread_gen, "general", "telegram")

        # Conversación de irene: seed directo para que emp-irene tenga un hilo propio que leer.
        with _admin() as c:
            cid = c.execute(
                "INSERT INTO memoria.conversaciones (area_id, project_id, canal, thread_id) "
                "VALUES ('requisitos', 'irene', 'telegram', %s) RETURNING id",
                (cls.thread_irene,),
            ).fetchone()[0]
            c.execute(
                "INSERT INTO memoria.mensajes (conversacion_id, rol, contenido) VALUES (%s, 'user', %s)",
                (cid, f"{PREFIX} mensaje irene"),
            )

    @classmethod
    def tearDownClass(cls):
        with _admin() as c:
            c.execute("DELETE FROM memoria.aristas WHERE metadata::text LIKE %s", (f"%{PREFIX}%",))
            c.execute("DELETE FROM memoria.chunks WHERE ref LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.entidades WHERE ref LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.core_memory WHERE bloque LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.cache_semantica WHERE query LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.mensajes WHERE contenido LIKE %s", (f"{PREFIX}%",))
            c.execute("DELETE FROM memoria.conversaciones WHERE thread_id LIKE %s", (f"{PREFIX}%",))

    def test_flujo_completo_root_end_to_end(self):
        tid = _uid("thread-root")
        resumen_esperado = _uid("resumen")
        tipo = _uid("tipo-flow")
        ref_tmp = _uid("tmp")
        ref_a = _uid("dup-a")
        ref_b = _uid("dup-b")
        bloque = _uid("core")
        q = _uid("cache-root")

        for i in range(25):
            conversacion.add(f"{PREFIX} root mensaje {i}", "yony", tid, "general", "telegram")

        out_read = _run(conversacion.read, "yony", tid, "general")
        self.assertIn(f"{PREFIX} root mensaje 24", out_read)

        resumen = conversacion.consolidar(
            "yony", tid, "general", max_recientes=20,
            resumidor=lambda _: resumen_esperado,
        )
        self.assertEqual(resumen, resumen_esperado)

        hechos = conversacion.extraer_hechos(
            "yony", tid, "general",
            extractor=lambda _texto: [
                {"ref": ref_tmp, "tipo": tipo, "contenido": f"{PREFIX} temporal a invalidar"},
                {"ref": ref_a, "tipo": tipo, "contenido": f"{PREFIX} duplicado consolidable"},
                {"ref": ref_b, "tipo": tipo, "contenido": f"{PREFIX} duplicado consolidable"},
            ],
        )
        self.assertEqual(len(hechos), 3)

        memoria.invalidar("yony", ref_tmp)
        out_hidden = _run(memoria.search, f"{PREFIX} temporal a invalidar", "yony")
        self.assertNotIn(ref_tmp, out_hidden)

        memoria.consolidar("yony", umbral=0.95)
        with _admin() as c:
            tmp_inv = c.execute(
                "SELECT invalid_at IS NOT NULL FROM memoria.entidades WHERE ref=%s",
                (ref_tmp,),
            ).fetchone()[0]
            vigentes_dup = c.execute(
                "SELECT COUNT(*) FROM memoria.entidades WHERE ref IN (%s,%s) AND invalid_at IS NULL",
                (ref_a, ref_b),
            ).fetchone()[0]
        self.assertTrue(tmp_inv)
        self.assertEqual(vigentes_dup, 1)

        memoria.core_replace("yony", bloque, "línea-1")
        memoria.core_append("yony", bloque, "línea-2")
        with _admin() as c:
            core = c.execute(
                "SELECT contenido FROM memoria.core_memory WHERE sub='yony' AND bloque=%s",
                (bloque,),
            ).fetchone()[0]
        self.assertIn("línea-1", core)
        self.assertIn("línea-2", core)

        memoria.cache_store("yony", q, "respuesta-root", "general", "johnny-engineering")
        resp, score = memoria.cache_lookup("yony", q, umbral=0.90)
        self.assertEqual(resp, "respuesta-root")
        self.assertIsNotNone(score)

    def test_aislamiento_de_lectura_en_cada_capa(self):
        out_mkt = _run(memoria.search, f"{PREFIX} dato marketing exclusivo", "emp-mkt")
        self.assertIn(self.ref_mkt, out_mkt)
        self.assertNotIn(self.ref_gen, out_mkt)
        self.assertNotIn(self.ref_irene, out_mkt)

        out_irene = _run(memoria.search, f"{PREFIX} dato irene exclusivo", "emp-irene")
        self.assertIn(self.ref_irene, out_irene)
        self.assertNotIn(self.ref_mkt, out_irene)
        self.assertNotIn(self.ref_gen, out_irene)

        out_conv_mkt = _run(conversacion.read, "emp-mkt", self.thread_mkt, "marketing")
        self.assertIn(f"{PREFIX} mensaje marketing", out_conv_mkt)
        out_conv_irene = _run(conversacion.read, "emp-irene", self.thread_irene, "requisitos")
        self.assertIn(f"{PREFIX} mensaje irene", out_conv_irene)
        with self.assertRaises(SystemExit):
            conversacion.read("emp-mkt", self.thread_gen, "general")
        with self.assertRaises(SystemExit):
            conversacion.read("emp-irene", self.thread_mkt, "marketing")

        resp_mkt, _ = memoria.cache_lookup("emp-mkt", self.q_mkt, umbral=0.90)
        self.assertEqual(resp_mkt, "resp-marketing")
        resp_irene, _ = memoria.cache_lookup("emp-irene", self.q_irene, umbral=0.90)
        self.assertEqual(resp_irene, "resp-irene")
        resp_none_mkt, _ = memoria.cache_lookup("emp-mkt", self.q_gen, umbral=0.90)
        # emp-mkt NO debe filtrar respuestas de OTRA área/proyecto (puede devolver la suya de
        # marketing por similitud semántica — eso es correcto en un semantic cache)
        self.assertNotIn(resp_none_mkt, ("resp-general", "resp-irene"))
        resp_none_irene, _ = memoria.cache_lookup("emp-irene", self.q_mkt, umbral=0.90)
        self.assertNotIn(resp_none_irene, ("resp-marketing", "resp-general"))

    def test_non_root_deberia_poder_escribir_en_su_scope_en_todas_las_capas(self):
        tid_mkt = _uid("own-thread-mkt")
        ref_irene = _uid("own-fact-irene")
        q_mkt = _uid("own-cache-mkt")

        with self.subTest("conversacion.add emp-mkt marketing"):
            try:
                conversacion.add(f"{PREFIX} add marketing permitido", "emp-mkt", tid_mkt, "marketing", "telegram")
            except Exception as e:  # pragma: no cover - auditoría: queremos ver la excepción real
                self.fail(f"emp-mkt no pudo escribir su conversación de marketing: {e}")

        with self.subTest("memoria.extraer_hecho emp-irene requisitos"):
            try:
                memoria.extraer_hecho(
                    "emp-irene", ref_irene, "audit-own", "requisitos", "irene",
                    f"{PREFIX} hecho irene permitido"
                )
            except Exception as e:  # pragma: no cover
                self.fail(f"emp-irene no pudo persistir un hecho propio: {e}")

        with self.subTest("memoria.cache_store emp-mkt marketing"):
            try:
                memoria.cache_store("emp-mkt", q_mkt, "resp-own-mkt", "marketing", "johnny-engineering")
            except Exception as e:  # pragma: no cover
                self.fail(f"emp-mkt no pudo escribir cache en su propia área: {e}")

        resp, _ = memoria.cache_lookup("emp-mkt", q_mkt, umbral=0.90)
        self.assertEqual(resp, "resp-own-mkt")


if __name__ == "__main__":
    unittest.main(verbosity=2)
