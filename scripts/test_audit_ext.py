#!/usr/bin/env python3
"""test_audit_ext.py — pruebas exhaustivas del event log append-only (audit.py).

Cubre: cadena de hash, tamper por campo, encadenamiento prev_hash, actores/acciones
variados, unicode, TOCTOU (BEGIN IMMEDIATE), y verificación sobre BD temporal.
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import audit


class AuditBase(unittest.TestCase):
    def setUp(self):
        self._orig_db = audit.DB
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        audit.DB = Path(self._tmp.name)

    def tearDown(self):
        audit.DB = self._orig_db
        for suffix in ("", "-wal", "-shm"):
            Path(self._tmp.name + suffix).unlink(missing_ok=True)


class TestCadenaHash(AuditBase):
    def test_primer_evento_prev_hash_none(self):
        audit.append("a", "create", "REQ", "R1", "x")
        c = sqlite3.connect(self._tmp.name)
        ph = c.execute("SELECT prev_hash FROM events WHERE id=1").fetchone()[0]
        c.close()
        self.assertIsNone(ph)

    def test_encadenamiento_prev_hash(self):
        audit.append("a", "create", "REQ", "R1", "x")
        audit.append("a", "update", "REQ", "R1", "y")
        c = sqlite3.connect(self._tmp.name)
        h1 = c.execute("SELECT hash FROM events WHERE id=1").fetchone()[0]
        ph2 = c.execute("SELECT prev_hash FROM events WHERE id=2").fetchone()[0]
        c.close()
        self.assertEqual(h1, ph2, "prev_hash del evento 2 debe ser el hash del evento 1")

    def test_cadena_verifica_100_eventos(self):
        for i in range(100):
            audit.append(f"actor{i % 5}", "action", "ENT", f"E{i}", f"detalle {i}")
        ok, msg = audit.verify()
        self.assertTrue(ok, msg)

    def test_hash_determinista(self):
        h1 = audit._hash("p", "t", "a", "ac", "et", "e", "d")
        h2 = audit._hash("p", "t", "a", "ac", "et", "e", "d")
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)  # sha256


class TestTamper(AuditBase):
    def _append_one(self):
        audit.append("a", "create", "REQ", "R1", "d")

    def test_tamper_actor_detectado(self):
        self._append_one()
        c = sqlite3.connect(self._tmp.name)
        c.execute("UPDATE events SET actor='HACKED' WHERE id=1")
        c.commit(); c.close()
        ok, _ = audit.verify()
        self.assertFalse(ok)

    def test_tamper_action_detectado(self):
        self._append_one()
        c = sqlite3.connect(self._tmp.name)
        c.execute("UPDATE events SET action='HACKED' WHERE id=1")
        c.commit(); c.close()
        ok, _ = audit.verify()
        self.assertFalse(ok)

    def test_tamper_detail_detectado(self):
        self._append_one()
        c = sqlite3.connect(self._tmp.name)
        c.execute("UPDATE events SET detail='HACKED' WHERE id=1")
        c.commit(); c.close()
        ok, _ = audit.verify()
        self.assertFalse(ok)

    def test_tamper_entity_detectado(self):
        self._append_one()
        c = sqlite3.connect(self._tmp.name)
        c.execute("UPDATE events SET entity_id='HACKED' WHERE id=1")
        c.commit(); c.close()
        ok, _ = audit.verify()
        self.assertFalse(ok)

    def test_tamper_prev_hash_detectado(self):
        audit.append("a", "create", "REQ", "R1", "x")
        audit.append("a", "update", "REQ", "R1", "y")
        c = sqlite3.connect(self._tmp.name)
        c.execute("UPDATE events SET prev_hash='HACKED' WHERE id=2")
        c.commit(); c.close()
        ok, _ = audit.verify()
        self.assertFalse(ok)

    def test_borrado_de_evento_detectado(self):
        self._append_one()
        audit.append("a", "update", "REQ", "R1", "y")
        c = sqlite3.connect(self._tmp.name)
        c.execute("DELETE FROM events WHERE id=1")
        c.commit(); c.close()
        ok, _ = audit.verify()
        self.assertFalse(ok)


class TestContenido(AuditBase):
    def test_unicode_en_detail(self):
        audit.append("actor", "create", "REQ", "R-ü", "detalle con acentos áéíóú y ñ")
        ok, _ = audit.verify()
        self.assertTrue(ok)

    def test_detail_vacio(self):
        audit.append("a", "c", "E", "e")
        ok, _ = audit.verify()
        self.assertTrue(ok)

    def test_actor_varios(self):
        for actor in ["cli", "docs-agent", "operador", "root", "yony"]:
            audit.append(actor, "run", "STATE", "x", "")
        ok, _ = audit.verify()
        self.assertTrue(ok)

    def test_recent_limite(self):
        for i in range(30):
            audit.append("a", "c", "E", str(i), "")
        self.assertEqual(len(audit.recent(10)), 10)

    def test_recent_orden_descendente(self):
        for i in range(5):
            audit.append("a", "c", "E", str(i), "")
        rows = audit.recent(5)
        ids = [r[0] for r in rows]
        self.assertEqual(ids, sorted(ids, reverse=True))


class TestTOCTOU(AuditBase):
    def test_append_concurrente_no_rompe_cadena(self):
        import threading
        errors = []
        def worker(n):
            try:
                for i in range(20):
                    audit.append(f"w{n}", "write", "E", f"{n}-{i}", "")
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(errors, [], f"errores en escritura concurrente: {errors}")
        ok, msg = audit.verify()
        self.assertTrue(ok, msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
