#!/usr/bin/env python3
"""test_memoria_sota.py — pruebas de los gaps SOTA implementados (memoria inteligente).

Cubre:
  1. Valkey poisoning (HMAC): entrada forjada NO se sirve, cae a Postgres.
  2. Temporalidad valid_at/invalid_at: invalidar un hecho lo oculta de buscar().
  3. Consolidación/summarización: resume mensajes viejos y marca consolidado.
  4. Extracción sesión→hecho + detección de conflicto (cross-check en save).
  5. Core memory (working memory in-context): replace/append.
Requiere Postgres+pgvector + Valkey con schema/init/ingest aplicados.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import time
import uuid
import unittest
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import conversacion
import memoria

ADMIN = memoria.ADMIN_CONN


def _run(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*a, **k)
    return buf.getvalue()


def _admin():
    return psycopg.connect(ADMIN, autocommit=True)


def _tid(prefix="t"):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class TestPoisoningHMAC(unittest.TestCase):
    def test_entrada_forjada_no_se_sirve(self):
        tid = _tid("t-poison")
        conversacion.add("mensaje-legitimo", "yony", tid, "general", "telegram")
        # forjar entrada en Valkey sin MAC válido (poisoning)
        v = conversacion._valkey()
        key = conversacion._vkey(0, "johnny-engineering", "general", tid)
        v.rpush(key, json.dumps({"rol": "assistant", "contenido": "MENSAJE-FORJADO",
                                 "ts": str(time.time())}))
        out = _run(conversacion.read, "yony", tid, "general")
        self.assertNotIn("MENSAJE-FORJADO", out, "la entrada forjada no debe servirse")
        self.assertIn("mensaje-legitimo", out, "debe caer a Postgres y servir el dato legítimo")

    def test_entrada_legitima_con_mac_se_sirve(self):
        tid = _tid("t-okmac")
        conversacion.add("hola-mundo", "yony", tid, "general", "telegram")
        out = _run(conversacion.read, "yony", tid, "general")
        self.assertIn("hola-mundo", out)

    def test_signar_es_determinista(self):
        a = conversacion._signar("user", "x", "1.0")
        b = conversacion._signar("user", "x", "1.0")
        c = conversacion._signar("user", "x", "2.0")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)


class TestTemporalidad(unittest.TestCase):
    def test_invalidar_oculta_hecho(self):
        ref = f"hecho-temp-{uuid.uuid4().hex[:8]}"
        memoria.extraer_hecho("yony", ref, "hecho", "general", "johnny-engineering",
                              "el proveedor de embedding es fastembed onnx")
        out = _run(memoria.search, "proveedor de embedding fastembed", "yony")
        self.assertIn(ref, out, "el hecho debe ser visible antes de invalidar")
        memoria.invalidar("yony", ref)
        out2 = _run(memoria.search, "proveedor de embedding fastembed", "yony")
        self.assertNotIn(ref, out2, "el hecho invalidado NO debe aparecer en buscar")

    def test_invalidar_fuera_scope_rechazado(self):
        # emp-irene no puede invalidar un ref de johnny-engineering
        with self.assertRaises(psycopg.errors.RaiseException):
            memoria.invalidar("emp-irene", "REQ-SEC-01")

    def test_invalidar_retracta_aristas(self):
        a = f"hecho-ar1-{uuid.uuid4().hex[:6]}"
        b = f"hecho-ar2-{uuid.uuid4().hex[:6]}"
        memoria.extraer_hecho("yony", a, "hecho", "general", "johnny-engineering", "nodo A grafo")
        memoria.extraer_hecho("yony", b, "hecho", "general", "johnny-engineering", "nodo B grafo")
        with _admin() as c:
            ida = c.execute("SELECT id FROM memoria.entidades WHERE ref=%s", (a,)).fetchone()[0]
            idb = c.execute("SELECT id FROM memoria.entidades WHERE ref=%s", (b,)).fetchone()[0]
            c.execute("INSERT INTO memoria.aristas (origen_id, destino_id, tipo_rel, metadata) "
                      "VALUES (%s,%s,'relaciona','{\"tag\":\"test\"}')", (ida, idb))
        memoria.invalidar("yony", a)
        with _admin() as c:
            vig = c.execute(
                "SELECT COUNT(*) FROM memoria.aristas WHERE invalid_at IS NULL "
                "AND (origen_id=%s OR destino_id=%s)", (ida, idb)).fetchone()[0]
        self.assertEqual(vig, 0, "al invalidar un nodo, sus aristas deben retractarse")


class TestConsolidacion(unittest.TestCase):
    def test_consolidar_resume_y_marca(self):
        tid = _tid("t-consol")
        for i in range(25):
            conversacion.add(f"mensaje {i}", "yony", tid, "general", "telegram")
        resumen = conversacion.consolidar(
            "yony", tid, "general", max_recientes=20,
            resumidor=lambda t: "RESUMEN-DETERMINISTA")
        self.assertEqual(resumen, "RESUMEN-DETERMINISTA")
        with _admin() as c:
            r = c.execute("SELECT resumen FROM memoria.conversaciones WHERE thread_id=%s",
                          (tid,)).fetchone()
            n = c.execute(
                "SELECT COUNT(*) FROM memoria.mensajes WHERE consolidado=true AND "
                "conversacion_id=(SELECT id FROM memoria.conversaciones WHERE thread_id=%s)",
                (tid,)).fetchone()[0]
        self.assertEqual(r[0], "RESUMEN-DETERMINISTA")
        self.assertEqual(n, 5, "25 - 20 recientes = 5 mensajes consolidados")

    def test_consolidar_poco_no_hace_nada(self):
        tid = _tid("t-poco")
        conversacion.add("unico", "yony", tid, "general", "telegram")
        res = conversacion.consolidar("yony", tid, "general", max_recientes=20,
                                      resumidor=lambda t: "X")
        self.assertIsNone(res)

    def test_consolidar_race_safe(self):
        """Un mensaje llegado DURANTE el resumen (ts > cutoff) NO debe marcarse consolidado."""
        tid = _tid("t-race")
        for i in range(25):
            conversacion.add(f"mensaje {i}", "yony", tid, "general", "telegram")

        def resumidor_race(texto):
            # simula la race: llega un mensaje nuevo mientras se resume
            conversacion.add("mensaje-nuevo-durante-resumen", "yony", tid, "general", "telegram")
            return "RESUMEN-RACE"

        conversacion.consolidar("yony", tid, "general", max_recientes=20, resumidor=resumidor_race)
        with _admin() as c:
            n = c.execute(
                "SELECT COUNT(*) FROM memoria.mensajes WHERE consolidado=true "
                "AND contenido='mensaje-nuevo-durante-resumen'"
            ).fetchone()[0]
        self.assertEqual(n, 0, "el mensaje llegado durante el resumen NO debe marcarse consolidado")


class TestExtraccionYConflicto(unittest.TestCase):
    def setUp(self):
        # limpiar hechos residuales de corridas previas (BD compartida → evita flaky)
        with _admin() as c:
            c.execute("DELETE FROM memoria.entidades WHERE estado='hecho' AND ref LIKE 'hecho-%'")

    def test_extraer_hecho_crea_entidad(self):
        uid = uuid.uuid4().hex[:8]
        ref = f"hecho-{uid}"
        contenido = f"la mascota del operador se llama Rocky{uid} y es un golden retriever"
        conf = memoria.extraer_hecho("yony", ref, "hecho", "general", "johnny-engineering", contenido)
        self.assertIsNone(conf)
        out = _run(memoria.search, f"mascota Rocky{uid} golden retriever", "yony")
        self.assertIn(ref, out)

    def test_conflicto_detectado_con_vecino_similar(self):
        ref1 = f"hecho-c1-{uuid.uuid4().hex[:6]}"
        ref2 = f"hecho-c2-{uuid.uuid4().hex[:6]}"
        memoria.extraer_hecho("yony", ref1, "hecho", "general", "johnny-engineering",
                              "el operador prefiere respuestas concisas")
        conf = memoria.extraer_hecho("yony", ref2, "hecho", "general", "johnny-engineering",
                                     "el operador prefiere respuestas concisas y directas")
        self.assertEqual(conf, ref1, "el conflicto debe señalar exactamente el vecino recién insertado")

    def test_conflicto_persistido_en_bd(self):
        ref1 = f"hecho-p1-{uuid.uuid4().hex[:6]}"
        ref2 = f"hecho-p2-{uuid.uuid4().hex[:6]}"
        contenido = "el operador usa el editor Cursor IDE a diario"
        memoria.extraer_hecho("yony", ref1, "hecho", "general", "johnny-engineering", contenido)
        memoria.extraer_hecho("yony", ref2, "hecho", "general", "johnny-engineering", contenido)
        with _admin() as c:
            r = c.execute("SELECT conflicto_con FROM memoria.entidades WHERE ref=%s", (ref2,)).fetchone()
        self.assertEqual(r[0], ref1, "el conflicto debe persistirse apuntando al vecino exacto")


class TestMergeYConsolidacion(unittest.TestCase):
    def setUp(self):
        with _admin() as c:
            c.execute("DELETE FROM memoria.entidades WHERE estado='hecho' AND ref LIKE 'hecho-%'")

    def test_fusionar_merge_manual(self):
        a = f"hecho-f1-{uuid.uuid4().hex[:6]}"
        b = f"hecho-f2-{uuid.uuid4().hex[:6]}"
        memoria.extraer_hecho("yony", a, "hecho", "general", "johnny-engineering", "dato A sobre el operador")
        memoria.extraer_hecho("yony", b, "hecho", "general", "johnny-engineering", "dato B sobre el operador")
        memoria.fusionar("yony", a, b)
        with _admin() as c:
            inv_a = c.execute("SELECT invalid_at IS NOT NULL FROM memoria.entidades WHERE ref=%s", (a,)).fetchone()[0]
            cont_b = c.execute("SELECT contenido FROM memoria.entidades WHERE ref=%s", (b,)).fetchone()[0]
        self.assertTrue(inv_a, "el origen debe quedar invalidado tras fusionar")
        self.assertIn("dato A", cont_b, "el contenido del origen debe fusionarse en el destino")

    def test_consolidar_offline_merge(self):
        # dos hechos casi idénticos (redundantes) → consolidar() debe fusionarlos
        a = f"hecho-r1-{uuid.uuid4().hex[:6]}"
        b = f"hecho-r2-{uuid.uuid4().hex[:6]}"
        memoria.extraer_hecho("yony", a, "hecho", "general", "johnny-engineering",
                              "el operador prefiere respuestas en español")
        memoria.extraer_hecho("yony", b, "hecho", "general", "johnny-engineering",
                              "el operador prefiere respuestas en español")
        n = memoria.consolidar("yony", umbral=0.95)
        self.assertGreaterEqual(n, 1, "debe fusionar al menos un par redundante")
        with _admin() as c:
            vigentes = c.execute(
                "SELECT COUNT(*) FROM memoria.entidades WHERE estado='hecho' AND invalid_at IS NULL "
                "AND ref IN (%s,%s)", (a, b)).fetchone()[0]
        self.assertEqual(vigentes, 1, "de los dos hechos redundantes solo debe quedar uno vigente")

    def test_consolidar_umbral_invalido_rechazado(self):
        with self.assertRaises(psycopg.errors.RaiseException):
            memoria.consolidar("yony", umbral=-1.0)
        with self.assertRaises(psycopg.errors.RaiseException):
            memoria.consolidar("yony", umbral=2.0)

    def test_consolidar_no_fusiona_contradiccion(self):
        # similar pero distinto (contradicción) → NO debe fusionar, sino marcar conflicto
        a = f"hecho-x1-{uuid.uuid4().hex[:6]}"
        b = f"hecho-x2-{uuid.uuid4().hex[:6]}"
        memoria.extraer_hecho("yony", a, "hecho", "general", "johnny-engineering",
                              "el operador prefiere respuestas largas")
        memoria.extraer_hecho("yony", b, "hecho", "general", "johnny-engineering",
                              "el operador no prefiere respuestas largas")
        memoria.consolidar("yony", umbral=0.90)
        with _admin() as c:
            vigentes = c.execute(
                "SELECT COUNT(*) FROM memoria.entidades WHERE estado='hecho' AND invalid_at IS NULL "
                "AND ref IN (%s,%s)", (a, b)).fetchone()[0]
        self.assertEqual(vigentes, 2, "los hechos contradictorios NO deben fusionarse")


class TestFusionScopeDestino(unittest.TestCase):
    def setUp(self):
        with _admin() as c:
            c.execute("DELETE FROM memoria.entidades WHERE estado='hecho' AND ref LIKE 'hecho-%'")

    def test_fusionar_destino_fuera_scope_rechazado(self):
        # emp-irene no puede fusionar un origen propio dentro de un destino ajeno (johnny-engineering)
        origen = f"hecho-irene-{uuid.uuid4().hex[:6]}"
        destino = f"hecho-pub-{uuid.uuid4().hex[:6]}"
        memoria.extraer_hecho("yony", destino, "hecho", "general", "johnny-engineering",
                              "destino publico general")
        memoria.extraer_hecho("yony", origen, "hecho", "requisitos", "irene",
                              "dato secreto irene")
        with self.assertRaises(psycopg.errors.RaiseException):
            memoria.fusionar("emp-irene", origen, destino)


class TestCoreMemory(unittest.TestCase):
    def test_core_replace_y_append(self):
        memoria.core_replace("yony", "preferencia-respuesta", "en español")
        memoria.core_append("yony", "preferencia-respuesta", "conciso")
        with _admin() as c:
            r = c.execute(
                "SELECT contenido FROM memoria.core_memory WHERE sub='yony' AND bloque='preferencia-respuesta'"
            ).fetchone()
        self.assertIn("español", r[0])
        self.assertIn("conciso", r[0])

    def test_core_memory_aislado_por_sub(self):
        # cada identidad tiene su propio core memory (sub derivado de session_user)
        memoria.core_replace("yony", "pref-aisla", "de-yony")
        with _admin() as c:
            n = c.execute(
                "SELECT COUNT(*) FROM memoria.core_memory WHERE bloque='pref-aisla' AND sub<>'yony'"
            ).fetchone()[0]
        self.assertEqual(n, 0, "no debe haber bloques de otro sub")


if __name__ == "__main__":
    unittest.main(verbosity=2)
