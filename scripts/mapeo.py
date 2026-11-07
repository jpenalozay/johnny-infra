#!/usr/bin/env python3
"""mapeo.py — mapeo requisito → (estado, diseños, tests, descripción).

Fuente ÚNICA del estado de trazabilidad de cada requisito: refleja la implementación
REAL (qué scripts/esquemas existen y qué tests los verifican), no lo que se declara.

Este módulo es DATO puro (sin I/O) para que sea testeable de forma aislada.
Lo consume etl.py (migración) y puede consumirlo trace_db.py (verificación).

Semántica de estados (ADR-0004):
  draft     = propuesto, sin diseño ni test
  approved  = tiene diseño (componente) enlazado
  satisfied = aprobado Y tiene test enlazado
  deprecated = no aplica
"""
from __future__ import annotations

# descripción completa para los requisitos NF que la snapshot dejó truncados (".......")
DESCRIPCIONES_NF = {
    "REQ-NF-01": "Todo open source (licencias OSI), self-hosted, sin costo mensual recurrente; "
                 "rechaza SaaS pago y licencias no-OSI (SSPL/BSL/RSAL).",
    "REQ-NF-02": "Latencia percibida: streaming token-a-token; TTFT p99 ≤ 500 ms local; "
                 "sin bloqueo percibido del operador.",
    "REQ-NF-03": "Observabilidad: métricas de tokens por área + costo + alertas de fuga de datos a nube.",
    "REQ-NF-04": "Throughput concurrente ≥ 2 flujos sin degradación > 2×.",
    "REQ-NF-05": "Caché semántica con hit-rate medido y umbral cosine calibrado por área.",
}

# mapeo canónico: requisito -> estado objetivo + artefactos de diseño + refs de test
# Los artefactos referenciados DEBEN existir en el repo (los tests lo verifican).
MAPEO = {
    # ── control de acceso (SEC) ──────────────────────────────────────────────
    "REQ-SEC-01": {
        "estado": "satisfied",
        "disenos": ["schema_memoria.sql", "schema_conversacion.sql", "schema_semantic_cache.sql"],
        "tests": ["test_memoria.py", "test_seguridad_ext.py", "test_endurecimiento_ext.py"],
    },
    "REQ-SEC-02": {
        "estado": "satisfied",
        "disenos": ["schema_memoria.sql", "memoria.py"],
        "tests": ["test_memoria_scope.py"],
    },
    "REQ-SEC-03": {  # credencial única por rol implementada; TTL/rotación pendiente
        "estado": "approved",
        "disenos": ["memoria.py", "role_passwords.json"],
        "tests": ["test_seguridad_ext.py"],
    },
    # ── memoria (MEM) ───────────────────────────────────────────────────────
    "REQ-MEM-01": {
        "estado": "satisfied",
        "disenos": ["schema_memoria.sql", "schema_conversacion.sql", "memoria.py", "conversacion.py"],
        "tests": ["test_memoria.py", "test_conversacion.py", "test_integracion.py"],
    },
    "REQ-MEM-02": {  # temporalidad valid_at/invalid_at + invalidar() con scope (implementado)
        "estado": "satisfied",
        "disenos": ["schema_memoria.sql", "memoria.py"],
        "tests": ["test_memoria_sota.py"],
    },
    "REQ-MEM-03": {  # dedup sí; híbrido BM25 pendiente
        "estado": "approved",
        "disenos": ["memoria.py"],
        "tests": ["test_memoria.py"],
    },
    # ── no-envío-a-nube (INT) ───────────────────────────────────────────────
    "REQ-INT-01": {
        "estado": "draft",
        "disenos": [],
        "tests": [],
    },
    # ── flujo de feature (FEAT) ─────────────────────────────────────────────
    "REQ-FEAT-01": {
        "estado": "approved",
        "disenos": ["etl.py", "generate.py", "cli.py", "docs_agent.py"],
        "tests": ["test_scripts.py", "test_cli_ext.py"],
    },
    "REQ-FEAT-02": {
        "estado": "approved",
        "disenos": ["state_schema.sql", "cli.py", "trace_db.py"],
        "tests": ["test_cli_ext.py", "test_docs_pipeline.py"],
    },
    "REQ-FEAT-03": {
        "estado": "draft",  # texto_literal modelado pero NO poblado ni proyectado de punta a punta (backlog)
        "disenos": ["etl.py"],
        "tests": ["test_scripts.py"],
    },
    # ── no funcionales (NF) ─────────────────────────────────────────────────
    "REQ-NF-01": {  # decisión de stack (ADR-0001, por ID); no hay test unitario; verificado por arquitectura
        "estado": "approved",
        "disenos": ["ADR-0001"],
        "tests": [],
    },
    "REQ-NF-02": {
        "estado": "draft", "disenos": [], "tests": [],
    },
    "REQ-NF-03": {
        "estado": "draft", "disenos": [], "tests": [],
    },
    "REQ-NF-04": {
        "estado": "draft", "disenos": [], "tests": [],
    },
    "REQ-NF-05": {
        "estado": "approved",
        "disenos": ["schema_semantic_cache.sql", "memoria.py"],
        "tests": ["test_regresiones_fix.py"],
    },
    # ── gobernanza (GOV) ────────────────────────────────────────────────────
    "REQ-GOV-01": {
        "estado": "satisfied",
        "disenos": ["docs_agent.py", "audit.py"],
        "tests": ["test_audit_ext.py"],
    },
    "REQ-GOV-02": {
        "estado": "satisfied",
        "disenos": ["docs_agent.py"],
        "tests": ["test_audit_ext.py"],
    },
    "REQ-GOV-03": {
        "estado": "approved",
        "disenos": ["control_access.json", "memoria.py"],
        "tests": ["test_memoria.py"],
    },
}


def estado_para(rid: str) -> str:
    return MAPEO.get(rid, {}).get("estado", "draft")


def disenos_para(rid: str) -> list[str]:
    return list(MAPEO.get(rid, {}).get("disenos", []))


def tests_para(rid: str) -> list[str]:
    return list(MAPEO.get(rid, {}).get("tests", []))


def descripcion_para(rid: str, original: str) -> str:
    """Devuelve la descripción completa (override para NF truncados) o la original."""
    return DESCRIPCIONES_NF.get(rid, original)
