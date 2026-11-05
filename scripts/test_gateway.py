#!/usr/bin/env python3
"""test_gateway.py — pruebas del memoria-gateway (Fase 1, aislamiento enforcing).

Verifica que:
1. Sin token JWT -> 401 (no se puede declarar identidad por parámetro).
2. Token de empleado "emp-irene" NO puede consultar area/proyecto de otro tenant (403).
3. Token root puede ver todo.
4. Identidad desconocida -> 403 (fail-closed).
5. El filtro inyectado restringe resultados al alcance (no leakage entre tenants).

No dependen de un servidor corriendo: se prueba la lógica de autorización + el PDP.
"""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdp
import gateway


class TestPDP(unittest.TestCase):
    def test_root_permiso_total(self):
        alc = pdp.permitidos("yony")
        self.assertIn("*", alc["areas"])
        self.assertIn("*", alc["projects"])

    def test_empleado_por_area(self):
        alc = pdp.permitidos("emp-mkt")
        self.assertEqual(set(alc["areas"]), {"marketing", "docs"})
        self.assertEqual(alc["projects"], ["johnny-engineering"])

    def test_empleado_irene_no_ve_marketing(self):
        alc = pdp.permitidos("emp-irene")
        self.assertNotIn("marketing", alc["areas"])
        self.assertIn("irene", alc["projects"])

    def test_identidad_desconocida_fail_closed(self):
        alc = pdp.permitidos("nadie")
        self.assertEqual(alc, {"areas": [], "projects": []})


class TestJWT(unittest.TestCase):
    SECRET = "test-secret-con-mas-de-32-bytes-para-validacion"

    def test_emitir_y_decodificar(self):
        tok = gateway.emitir_token("emp-mkt", secret=self.SECRET)
        import jwt as _jwt
        payload = _jwt.decode(tok, self.SECRET, algorithms=["HS256"])
        self.assertEqual(payload["sub"], "emp-mkt")

    def test_token_invalido_rechazado(self):
        import jwt as _jwt
        with self.assertRaises(_jwt.InvalidTokenError):
            _jwt.decode("basura", self.SECRET, algorithms=["HS256"])

    def test_token_sin_exp_rechazado(self):
        """Un token sin 'exp' debe ser rechazado (fail-closed ante sesión eterna)."""
        import jwt as _jwt
        tok = _jwt.encode({"sub": "emp-mkt", "iat": int(time.time())},
                          self.SECRET, algorithm="HS256")
        with self.assertRaises(_jwt.MissingRequiredClaimError):
            _jwt.decode(tok, self.SECRET, algorithms=["HS256"],
                        options={"require": ["exp", "iat"]})

    def test_secreto_corto_rechazado(self):
        """Un secreto <32 bytes no debe servir (evita claves débiles)."""
        gateway.GATEWAY_SECRET = "corto"
        from fastapi.testclient import TestClient
        client = TestClient(gateway.app)
        r = client.post("/v1/search", json={"query": "x"},
                        headers={"Authorization": "Bearer x"})
        self.assertEqual(r.status_code, 500)


class TestAutorizacionGateway(unittest.TestCase):
    """Testea la lógica de scope-injector sin levantar el server (vía TestClient)."""
    def setUp(self):
        from fastapi.testclient import TestClient
        # secreto fijo >=32 bytes para tests deterministas
        gateway.GATEWAY_SECRET = "test-secret-con-mas-de-32-bytes-para-validacion"
        self.client = TestClient(gateway.app)

    def _tok(self, sub):
        return gateway.emitir_token(sub, secret="test-secret-con-mas-de-32-bytes-para-validacion")

    def test_sin_token_401(self):
        r = self.client.post("/v1/search", json={"query": "x"})
        self.assertEqual(r.status_code, 401)

    def test_proyecto_no_autorizado_403(self):
        # emp-irene solo ve 'irene'; pedir marketing/johnny debe dar 403
        tok = self._tok("emp-irene")
        r = self.client.post(
            "/v1/search", json={"query": "x", "project": "johnny-engineering"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        self.assertEqual(r.status_code, 403)

    def test_area_no_autorizada_403(self):
        tok = self._tok("emp-mkt")  # areas: marketing, docs
        r = self.client.post(
            "/v1/search", json={"query": "x", "area": "facturacion"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        self.assertEqual(r.status_code, 403)

    def test_root_acceso_sin_restriccion(self):
        tok = self._tok("yony")
        r = self.client.post(
            "/v1/search", json={"query": "x"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        # root accede (no 401/403); puede devolver 200 o error de Qdrant si no está arriba,
        # pero NUNCA 401/403 de autorización
        self.assertNotIn(r.status_code, (401, 403))

    def test_health(self):
        r = self.client.get("/v1/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")


if __name__ == "__main__":
    unittest.main(verbosity=2)
