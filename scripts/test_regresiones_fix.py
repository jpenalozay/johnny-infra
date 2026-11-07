#!/usr/bin/env python3
"""test_regresiones_fix.py — regresiones de los bugs ALTA hallados por el décimo hombre (gpt-5.4).

1. Colisión cross-project: el UNIQUE ahora incluye project_id; dos proyectos con el mismo
   area_id+thread_id NO deben mezclarse en una sola conversación.
2. Dedupe de semantic cache: UNIQUE(area_id, project_id, prompt_hash) + ON CONFLICT;
   dos cache_store del mismo query deben dejar 1 sola fila (upsert).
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

ADMIN = memoria.ADMIN_CONN
VEC = [0.01] * 384


def _root_conn():
    role = "memoria_yony"
    pw = memoria._role_passwords()[role]
    return psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True)


class TestCrossProjectNoColision(unittest.TestCase):
    def test_dos_proyectos_mismo_area_thread_no_se_mezclan(self):
        tid = "t-xproj-reg"
        with _root_conn() as c:
            # root (es_root) puede escribir a cualquier proyecto (skip de scope); chat_id=0 = local
            c.execute("SELECT memoria.add_mensaje(0, 'general','johnny-engineering',%s,'cli','user','msg-A',%s::vector)",
                      (tid, VEC))
            c.execute("SELECT memoria.add_mensaje(0, 'general','otro-proyecto',%s,'cli','user','msg-B',%s::vector)",
                      (tid, VEC))
        with psycopg.connect(ADMIN, autocommit=True) as c:
            n = c.execute("SELECT COUNT(*) FROM memoria.conversaciones WHERE thread_id=%s", (tid,)).fetchone()[0]
        self.assertEqual(n, 2, "dos proyectos con el mismo area+thread deben crear 2 conversaciones")

    def test_valkey_clave_incluye_proyecto_y_chat(self):
        self.assertEqual(conversacion._vkey(0, "p1", "a1", "t1"), "conv:0:p1:a1:t1")
        self.assertNotEqual(conversacion._vkey(0, "p1", "a1", "t1"),
                            conversacion._vkey(0, "p2", "a1", "t1"))
        # dos chats con el mismo (project, area, thread) NO deben colisionar (ADR-0016)
        self.assertNotEqual(conversacion._vkey(-1001, "p1", "a1", "t1"),
                            conversacion._vkey(-1002, "p1", "a1", "t1"))


class TestCacheDedupe(unittest.TestCase):
    def test_cache_store_upsert_no_duplica(self):
        q = "pregunta-reg-dedupe"
        memoria.cache_store("yony", q, "resp-A", "general", "johnny-engineering")
        memoria.cache_store("yony", q, "resp-B", "general", "johnny-engineering")
        with psycopg.connect(ADMIN, autocommit=True) as c:
            n = c.execute("SELECT COUNT(*) FROM memoria.cache_semantica WHERE query=%s", (q,)).fetchone()[0]
        self.assertEqual(n, 1, "el mismo query debe quedar en 1 fila (upsert por prompt_hash)")

    def test_cache_lookup_incrementa_hit_count(self):
        q = "pregunta-reg-hitcount"
        memoria.cache_store("yony", q, "resp-hit", "general", "johnny-engineering")
        # primer lookup acierta y debe incrementar hit_count
        r, _ = memoria.cache_lookup("yony", q, umbral=0.90)
        self.assertIsNotNone(r)
        with psycopg.connect(ADMIN, autocommit=True) as c:
            hc = c.execute("SELECT hit_count FROM memoria.cache_semantica WHERE query=%s", (q,)).fetchone()[0]
        self.assertGreaterEqual(hc, 1, "hit_count debe incrementarse en el acierto")


if __name__ == "__main__":
    unittest.main(verbosity=2)
