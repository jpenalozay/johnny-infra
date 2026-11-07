#!/usr/bin/env python3
"""test_docs_pipeline.py — pruebas de la parte documental (ETL, mapeo, trace_db, generate).

Verifica los invariantes que históricamente fallaron (y causaban "se ve inautomático"):
  1. ETL carga los 15 ADRs (snapshot 0000-0008 + docs/adr 0009-0014), no solo 9.
  2. Descripciones NF sin truncar (".......").
  3. El mapeo aplica estados/diseños/tests y respeta las invariantes del ciclo de vida.
  4. trace_db pasa sobre una BD correctamente mapeada y detecta violaciones.
  5. generate hace round-trip (REQ en BD == REQ en .md generado).
Usa BD temporal (no toca state.db real).
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import etl
import generate
import mapeo
import trace_db


class DocsBase(unittest.TestCase):
    def setUp(self):
        self._orig_etl_db = etl.DB
        self._orig_trace_db = trace_db.DB
        self._orig_gen_db = generate.DB
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        etl.DB = Path(self._tmp.name)
        trace_db.DB = Path(self._tmp.name)
        generate.DB = Path(self._tmp.name)

    def tearDown(self):
        etl.DB = self._orig_etl_db
        trace_db.DB = self._orig_trace_db
        generate.DB = self._orig_gen_db
        for suf in ("", "-wal", "-shm"):
            Path(self._tmp.name + suf).unlink(missing_ok=True)

    def _load_full(self) -> sqlite3.Connection:
        c = etl.conn()
        etl.load_schema(c)
        etl.load_solicitudes(c)
        etl.load_requisitos(c)
        etl.load_adrs(c)
        etl.load_documentos(c)
        etl.load_trazabilidad(c)
        etl.apply_mapeo(c)
        c.commit()
        return c


class TestETLAdrs(DocsBase):
    def test_carga_17_adrs(self):
        c = etl.conn()
        etl.load_schema(c)
        n = etl.load_adrs(c)
        c.commit()
        c.close()
        self.assertEqual(n, 17, "deben cargarse los 17 ADRs (0000-0016)")

    def test_adrs_nuevos_presentes(self):
        c = etl.conn()
        etl.load_schema(c)
        etl.load_adrs(c)
        c.commit()
        ids = {r[0] for r in c.execute("SELECT id FROM adrs")}
        c.close()
        for adr in ("ADR-0012", "ADR-0013", "ADR-0014", "ADR-0015", "ADR-0016"):
            self.assertIn(adr, ids, f"{adr} debe estar en state.db")

    def test_nf_descripciones_sin_truncar(self):
        c = etl.conn()
        etl.load_schema(c)
        etl.load_solicitudes(c)   # FK: requisitos.origen_sol_id → solicitudes
        etl.load_adrs(c)          # FK: requisitos.adr_id → adrs
        etl.load_requisitos(c)
        c.commit()
        rows = dict(c.execute("SELECT id, descripcion FROM requisitos WHERE dominio='NF'"))
        c.close()
        for rid, desc in rows.items():
            self.assertNotIn(".......", desc, f"{rid} con descripción truncada")
            self.assertGreater(len(desc), 20, f"{rid} descripción demasiado corta")


class TestMapeo(DocsBase):
    def test_mapeo_puebla_diseno_y_test(self):
        c = self._load_full()
        n_d = c.execute("SELECT COUNT(*) FROM requisito_diseno").fetchone()[0]
        n_t = c.execute("SELECT COUNT(*) FROM requisito_test").fetchone()[0]
        c.close()
        self.assertGreater(n_d, 0, "debe haber enlaces requisito→diseño")
        self.assertGreater(n_t, 0, "debe haber enlaces requisito→test")

    def test_invariante_satisfied_tiene_test(self):
        c = self._load_full()
        viol = c.execute(
            "SELECT r.id FROM requisitos r WHERE r.estado='satisfied' "
            "AND NOT EXISTS (SELECT 1 FROM requisito_test t WHERE t.requisito_id=r.id)"
        ).fetchall()
        c.close()
        self.assertEqual(viol, [], f"satisfied sin test: {viol}")

    def test_invariante_approved_tiene_diseno(self):
        c = self._load_full()
        viol = c.execute(
            "SELECT r.id FROM requisitos r WHERE r.estado='approved' "
            "AND NOT EXISTS (SELECT 1 FROM requisito_diseno d WHERE d.requisito_id=r.id)"
        ).fetchall()
        c.close()
        self.assertEqual(viol, [], f"approved sin diseño: {viol}")

    def test_mapeo_es_dato_consistente(self):
        # todo requisito en el MAPEO debe existir en la snapshot (sin ids fantasma)
        c = self._load_full()
        ids = {r[0] for r in c.execute("SELECT id FROM requisitos")}
        c.close()
        self.assertTrue(set(mapeo.MAPEO) <= ids,
                        f"ids en MAPEO inexistentes: {set(mapeo.MAPEO) - ids}")


class TestTraceDB(DocsBase):
    def test_pasa_sobre_bd_mapeada(self):
        c = self._load_full()
        c.close()
        total, viol = trace_db.check()
        self.assertGreater(total, 0)
        self.assertEqual(viol, [], f"violaciones inesperadas: {viol}")

    def test_detecta_satisfied_sin_test(self):
        c = self._load_full()
        # REQ-INT-01 es draft sin test; forzarlo a satisfied debe violar la invariante
        c.execute("UPDATE requisitos SET estado='satisfied' WHERE id='REQ-INT-01'")
        c.commit()
        c.close()
        _, viol = trace_db.check()
        self.assertTrue(any("REQ-INT-01" in v for v in viol),
                        "debe detectar satisfied sin test")


class TestGenerate(DocsBase):
    def test_roundtrip_requisitos(self):
        c = self._load_full()
        c.close()
        gc = generate.conn()  # row_factory=Row (gen_requisitos indexa por nombre de columna)
        texto = generate.gen_requisitos(gc)
        n_db = gc.execute("SELECT COUNT(*) FROM requisitos").fetchone()[0]
        gc.close()
        n_gen = texto.count("**REQ-")
        self.assertEqual(n_db, n_gen, "round-trip REQ BD vs .md generado")


if __name__ == "__main__":
    unittest.main(verbosity=2)
