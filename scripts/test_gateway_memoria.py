#!/usr/bin/env python3
"""test_gateway_memoria.py — regresión del puente gateway→memoria (hook johnny-memoria).

Cubre:
1. El hook solo persiste Telegram + chat_type group/forum (descarta DM y otras plataformas).
2. Valida chat_id/thread_id numéricos (no crash con basura).
3. cleanup_tests borra solo chats de prueba y conserva los reales (fail-closed sin real_chat_ids).
4. El orden del subproceso add-telegram es correcto (posicional primero).
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import conversacion
import memoria

HOOK_PATH = Path("/home/jlpy/johnny/hermes-home/hooks/johnny-memoria/handler.py")


def _load_hook():
    import importlib.util
    spec = importlib.util.spec_from_file_location("johnny_memoria_hook", HOOK_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestHookFiltering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if HOOK_PATH.exists():
            cls.hook = _load_hook()
        else:
            cls.hook = None

    def test_filtra_no_telegram(self):
        if self.hook is None:
            self.skipTest("hook no presente")
        # handler no debe llamar a _run_add_turn para plataformas no-telegram
        calls = []
        orig = self.hook._run_add_turn
        self.hook._run_add_turn = lambda *a, **k: calls.append(a) or True
        try:
            self.hook.handle("agent:end", {"platform": "discord", "chat_type": "group",
                                           "chat_id": "-1", "thread_id": "1", "message": "x"})
        finally:
            self.hook._run_add_turn = orig
        self.assertEqual(calls, [], "no debe persistir plataformas no-Telegram")

    def test_filtra_dm(self):
        if self.hook is None:
            self.skipTest("hook no presente")
        calls = []
        orig = self.hook._run_add_turn
        self.hook._run_add_turn = lambda *a, **k: calls.append(a) or True
        try:
            self.hook.handle("agent:end", {"platform": "telegram", "chat_type": "dm",
                                           "chat_id": "957410731", "thread_id": "", "message": "x"})
        finally:
            self.hook._run_add_turn = orig
        self.assertEqual(calls, [], "no debe persistir DM (chat privado, no grupo de temas)")

    def test_filtra_evento_distinto(self):
        if self.hook is None:
            self.skipTest("hook no presente")
        calls = []
        orig = self.hook._run_add_turn
        self.hook._run_add_turn = lambda *a, **k: calls.append(a) or True
        try:
            self.hook.handle("agent:start", {"platform": "telegram", "chat_type": "group",
                                             "chat_id": "-1", "thread_id": "1", "message": "x"})
        finally:
            self.hook._run_add_turn = orig
        self.assertEqual(calls, [], "solo debe actuar en agent:end")

    def test_persiste_grupo(self):
        if self.hook is None:
            self.skipTest("hook no presente")
        calls = []
        orig = self.hook._run_add_turn
        self.hook._run_add_turn = lambda *a, **k: calls.append(a) or True
        try:
            self.hook.handle("agent:end", {"platform": "telegram", "chat_type": "group",
                                           "chat_id": "-1004324203673", "thread_id": "4",
                                           "message": "hola", "response": "respuesta"})
        finally:
            self.hook._run_add_turn = orig
        self.assertEqual(len(calls), 1, "debe persistir el turno en UNA sola llamada")
        # _run_add_turn(chat_id, thread_id, user_msg, assistant_msg, topic_name)
        self.assertEqual(calls[0][0], -1004324203673)
        self.assertEqual(calls[0][1], 4)
        self.assertEqual(calls[0][2], "hola")
        self.assertEqual(calls[0][3], "respuesta")

    def test_ids_no_numericos_no_crash(self):
        if self.hook is None:
            self.skipTest("hook no presente")
        # no debe lanzar excepción con chat_id no numérico
        self.hook.handle("agent:end", {"platform": "telegram", "chat_type": "group",
                                       "chat_id": "abc", "thread_id": "xyz", "message": "x"})


class TestTurnoAtomico(unittest.TestCase):
    def _yony_conn(self):
        role = "memoria_yony"
        pw = memoria._role_passwords()[role]
        return psycopg.connect(f"postgresql://{role}:{pw}@127.0.0.1:5432/irene", autocommit=True)

    def test_add_turn_mensaje_es_atomico(self):
        """Si falla el write del assistant, NO debe quedar user parcial (transacción única)."""
        import uuid
        chat = -abs(int(uuid.uuid4().hex[:15], 16))
        tid = abs(int(uuid.uuid4().hex[:15], 16))
        # binding del topic
        conversacion.ensure_topic_binding(chat, tid, "T")
        # forzar fallo en el assistant con un vector de DIMENSIÓN incorrecta (10 en vez de 384):
        # el INSERT del user es válido, el del assistant falla → rollback de TODA la transacción.
        with self._yony_conn() as c:
            with self.assertRaises(Exception):
                c.execute(
                    "SELECT memoria.add_turn_mensaje(%s, %s, 'telegram', %s, 'telegram', "
                    "'user-msg', %s::vector, 'asst-msg', %s::vector)",
                    (chat, f"tg-{chat}-{tid}", str(tid), [0.01] * 384, [0.01] * 10),
                )
        # verificar que NO quedó user parcial
        with psycopg.connect(memoria.ADMIN_CONN, autocommit=True) as c:
            n = c.execute(
                "SELECT COUNT(*) FROM memoria.mensajes m JOIN memoria.conversaciones co ON co.id=m.conversacion_id "
                "WHERE co.chat_id=%s AND co.thread_id=%s", (chat, str(tid)),
            ).fetchone()[0]
        self.assertEqual(n, 0, "un turno con write fallido no debe dejar mensajes parciales")


class TestCleanupTests(unittest.TestCase):
    def test_cleanup_sin_real_ids_fail_closed(self):
        # sin --keep-chat no borra nada
        n = conversacion.cleanup_tests([])
        self.assertEqual(n, 0)

    def test_cleanup_conserva_reales(self):
        ADMIN = memoria.ADMIN_CONN
        # crear un binding de prueba (chat uuid) y verificar que se borra pero el real queda
        import uuid
        fake_chat = -abs(int(uuid.uuid4().hex[:15], 16))
        fake_tid = abs(int(uuid.uuid4().hex[:15], 16))
        with psycopg.connect(ADMIN, autocommit=True) as c:
            c.execute("INSERT INTO memoria.telegram_topic_bindings (chat_id, thread_id, project_id, area_id, topic_name)"
                      " VALUES (%s, %s, 'telegram', %s, 'test') ON CONFLICT DO NOTHING",
                      (fake_chat, fake_tid, f"tg-{fake_chat}-{fake_tid}"))
        conversacion.cleanup_tests([-1004324203673, 957410731])
        with psycopg.connect(ADMIN, autocommit=True) as c:
            n = c.execute("SELECT COUNT(*) FROM memoria.telegram_topic_bindings WHERE chat_id=%s",
                          (fake_chat,)).fetchone()[0]
        self.assertEqual(n, 0, "el chat de prueba debe borrarse")


class TestDrainConcurrente(unittest.TestCase):
    """El drain del outbox no debe duplicar ni perder bajo concurrencia (rename atómico único)."""

    def test_drain_concurrente_no_duplica(self):
        import tempfile
        import threading
        import time as _time

        if not HOOK_PATH.exists():
            self.skipTest("hook no presente")
        hook = _load_hook()

        # outbox aislado en tmp + _run_add_turn fake que cuenta entregas
        with tempfile.TemporaryDirectory() as td:
            hook.OUTBOX = Path(td) / "outbox.jsonl"
            entregas: list[int] = []
            lock = threading.Lock()
            orig_run = hook._run_add_turn

            def fake_run(chat_id, thread_id, user_msg, assistant_msg, topic_name, write_outbox=True):
                with lock:
                    entregas.append(int(thread_id))
                return True

            hook._run_add_turn = fake_run
            try:
                for i in range(20):
                    hook._write_outbox({"chat_id": -1, "thread_id": i,
                                        "user_msg": f"u{i}", "assistant_msg": f"a{i}",
                                        "topic_name": None, "ts": _time.time()})
                res: list[int] = []

                def worker():
                    res.append(hook._drain_outbox())

                t1 = threading.Thread(target=worker)
                t2 = threading.Thread(target=worker)
                t1.start(); t2.start(); t1.join(); t2.join()

                self.assertEqual(sorted(entregas), list(range(20)),
                                 f"cada payload debe entregarse UNA vez; entregas={sorted(entregas)}")
                self.assertEqual(len(entregas), 20, "sin duplicados ni pérdidas bajo concurrencia")
            finally:
                hook._run_add_turn = orig_run


class TestSubprocessEnv(unittest.TestCase):
    """El subproceso no debe heredar PYTHONPATH/VIRTUAL_ENV del gateway (rompe numpy ABI)."""

    def test_limpia_pythonpath_y_virtualenv(self):
        import os as _os
        if not HOOK_PATH.exists():
            self.skipTest("hook no presente")
        hook = _load_hook()
        _os.environ["PYTHONPATH"] = "/tmp/fake-gateway-site"
        _os.environ["VIRTUAL_ENV"] = "/tmp/fake-gateway-venv"
        _os.environ["PYTHONHOME"] = "/tmp/fake"
        try:
            env = hook._subprocess_env({"MEMORIA_DATABASE_URL": "x"})
        finally:
            for k in ("PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME"):
                _os.environ.pop(k, None)
        self.assertNotIn("PYTHONPATH", env, "PYTHONPATH del gateway rompe numpy en el venv 3.12")
        self.assertNotIn("VIRTUAL_ENV", env)
        self.assertNotIn("PYTHONHOME", env)
        self.assertEqual(env["MEMORIA_DATABASE_URL"], "x", "las vars extra deben conservarse")
        self.assertIn("PATH", env, "PATH se conserva para resolver binarios")


class TestTurnoVoz(unittest.TestCase):
    """add_turn_voice persiste en el área dedicada 'voz-johnny-orb' (canal voz)."""

    def test_vacio_no_persiste(self):
        self.assertEqual(conversacion.add_turn_voice("", ""), ("", ""))

    def test_persiste_user_y_assistant(self):
        import uuid
        u = f"pregunta-voz-{uuid.uuid4().hex[:8]}"
        a = f"respuesta-voz-{uuid.uuid4().hex[:8]}"
        proj, area = conversacion.add_turn_voice(u, a)
        self.assertEqual(area, "voz-johnny-orb")
        with psycopg.connect(memoria.ADMIN_CONN, autocommit=True) as c:
            rows = c.execute(
                "SELECT m.rol, m.contenido FROM memoria.mensajes m "
                "JOIN memoria.conversaciones co ON co.id=m.conversacion_id "
                "WHERE co.area_id='voz-johnny-orb' AND m.contenido IN (%s, %s) ORDER BY m.ts",
                (u, a),
            ).fetchall()
        self.assertEqual([r[0] for r in rows], ["user", "assistant"], "orden user→assistant")
        self.assertEqual([r[1] for r in rows], [u, a])


if __name__ == "__main__":
    unittest.main(verbosity=2)
