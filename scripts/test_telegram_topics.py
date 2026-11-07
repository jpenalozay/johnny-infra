#!/usr/bin/env python3
"""test_telegram_topics.py — aislamiento de topics de Telegram (ADR-0016).

Cubre los fallos CRÍTICO/ALTO hallados por el décimo hombre (gpt-5.4):
1. Dos grupos con el mismo thread_id NO colisionan (chat_id en la clave de conversación).
2. La lectura NO mezcla áreas/proyectos que comparten thread_id (filtro exacto por chat_id+project+area).
3. Auto-binding determinista: un topic nuevo queda aislado sin intervención manual, idempotente.
4. Fail-closed: un binding deshabilitado no se resuelve y NUNCA cae a un área global.
5. Un topic "irene" NO cae a johnny-engineering (project_id explícito vía binding).
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import conversacion
import memoria

ADMIN = memoria.ADMIN_CONN


def _run(fn, *args, **kwargs) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*args, **kwargs)
    return buf.getvalue()


def _root_conn():
    role = "memoria_yony"
    pw = memoria._role_passwords()[role]
    return psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True)


def _flush_valkey():
    try:
        conversacion._valkey().flushdb()
    except Exception:
        pass


def _n_convs(thread_id):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        return c.execute("SELECT COUNT(*) FROM memoria.conversaciones WHERE thread_id=%s",
                         (thread_id,)).fetchone()[0]


class TestTelegramTopics(unittest.TestCase):
    def test_dos_grupos_mismo_thread_no_colisionan(self):
        """Dos grupos distintos con thread_id=1 (General) no se pisan (chat_id en la clave)."""
        chat_a, chat_b = -4000000001, -4000000002
        tid = "1"
        _flush_valkey()
        conversacion.ensure_topic_binding(chat_a, int(tid), "Memoria A")
        conversacion.ensure_topic_binding(chat_b, int(tid), "Memoria B")
        conversacion.add("mensaje-solo-A", "yony", tid, "memoria-a", "telegram",
                         chat_id=chat_a, project_id="telegram")
        conversacion.add("mensaje-solo-B", "yony", tid, "memoria-b", "telegram",
                         chat_id=chat_b, project_id="telegram")

        # forzar fallthrough Postgres (borrar Valkey) y leer el chat A: no debe traer B
        _flush_valkey()
        out_a = _run(conversacion.read, "yony", tid, "memoria-a", chat_id=chat_a, project_id="telegram")
        out_b = _run(conversacion.read, "yony", tid, "memoria-b", chat_id=chat_b, project_id="telegram")
        self.assertIn("mensaje-solo-A", out_a)
        self.assertNotIn("mensaje-solo-B", out_a, "la lectura del chat A filtró mensajes del chat B")
        self.assertIn("mensaje-solo-B", out_b)
        self.assertNotIn("mensaje-solo-A", out_b)

    def test_lectura_no_mezcla_mismo_thread_distintas_areas(self):
        """El bug crítico: mismo thread_id en áreas distintas NO debe mezclar mensajes al leer."""
        chat = -4000000010
        tid = "777"
        _flush_valkey()
        conversacion.add("msg-general-root", "yony", tid, "general", "telegram",
                         chat_id=chat, project_id="johnny-engineering")
        conversacion.add("msg-marketing-root", "yony", tid, "marketing", "telegram",
                         chat_id=chat, project_id="otro-proyecto")
        _flush_valkey()
        out_g = _run(conversacion.read, "yony", tid, "general",
                     chat_id=chat, project_id="johnny-engineering")
        self.assertIn("msg-general-root", out_g)
        self.assertNotIn("msg-marketing-root", out_g, "no debe mezclar mensajes de marketing")

    def test_auto_binding_determinista_idempotente(self):
        """Un topic nuevo se auto-bindea a su propia área; la segunda llamada no duplica."""
        chat = -4000000020
        tid = 88
        proj, area = conversacion.ensure_topic_binding(chat, tid, "Memoria Avanzada")
        self.assertEqual(area, "memoria-avanzada")
        self.assertEqual(proj, "telegram")
        proj2, area2 = conversacion.ensure_topic_binding(chat, tid, "Memoria Avanzada")
        self.assertEqual((proj2, area2), (proj, area), "auto-binding debe ser idempotente")
        with psycopg.connect(ADMIN, autocommit=True) as c:
            n = c.execute(
                "SELECT COUNT(*) FROM memoria.telegram_topic_bindings WHERE chat_id=%s AND thread_id=%s",
                (chat, tid),
            ).fetchone()[0]
        self.assertEqual(n, 1, "el auto-binding repetido no debe duplicar la fila")

    def test_fail_closed_binding_deshabilitado(self):
        """Un binding deshabilitado se resuelve a None (fail-closed), no cae a general."""
        chat = -4000000030
        tid = 99
        conversacion.ensure_topic_binding(chat, tid, "Privado")
        with psycopg.connect(ADMIN, autocommit=True) as c:
            c.execute("UPDATE memoria.telegram_topic_bindings SET enabled=false "
                      "WHERE chat_id=%s AND thread_id=%s", (chat, tid))
        self.assertIsNone(conversacion.resolve_topic(chat, tid),
                          "un binding deshabilitado debe fail-closed (None)")

    def test_topic_irene_no_cae_a_johnny_engineering(self):
        """add_telegram('irene') deja la conversación en project='telegram', area='irene'."""
        chat = -4000000040
        tid = 101
        conversacion.add_telegram(chat, tid, "requisito de irene", topic_name="irene")
        with psycopg.connect(ADMIN, autocommit=True) as c:
            row = c.execute(
                "SELECT project_id, area_id FROM memoria.conversaciones WHERE chat_id=%s AND thread_id=%s",
                (chat, str(tid)),
            ).fetchone()
        self.assertIsNotNone(row, "la conversación debe existir en su binding, no en johnny-engineering")
        self.assertEqual(row[0], "telegram")
        self.assertEqual(row[1], "irene")


if __name__ == "__main__":
    unittest.main(verbosity=2)
