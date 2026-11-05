#!/usr/bin/env python3
"""pdp.py — Policy Decision Point (PDP) y control de identidades para memoria-transversal.

Fase 1 (sin IdP externo aún): identidad y permisos viven en un archivo de control
local (JSON limpio, sin secretos). Sustituible por Authentik + control-db en Fase 2.

Regla de oro (ADR-0010): area_ids/project_ids se emiten AQUÍ (por identidad/rol),
nunca se derivan al leer. Fail-closed: identidad sin permisos => conjuntos vacíos.

Modelo RBAC sobre ABAC mínimo:
  personas[sub] -> { areas: [...], projects: [...], roles: [...] }
"""
from __future__ import annotations

import json
from pathlib import Path

CONTROL_FILE = Path(__file__).resolve().parent / "control_access.json"

# Tabla de control de ejemplo (Fase 1). En Fase 2 esto migra a Authentik + control-db.
_DEFAULT = {
    "personas": {
        "yony": {
            "nombre": "José Luis (root)",
            "areas": ["*"],           # root: acceso total
            "projects": ["*"],
            "roles": ["root"],
        },
        "emp-mkt": {
            "nombre": "Empleado Marketing",
            "areas": ["marketing", "docs"],
            "projects": ["johnny-engineering"],
            "roles": ["empleado"],
        },
        "emp-irene": {
            "nombre": "Empleado Irene",
            "areas": ["negocio", "facturacion", "requisitos"],
            "projects": ["irene"],
            "roles": ["empleado"],
        },
    }
}


def _load() -> dict:
    if not CONTROL_FILE.exists():
        CONTROL_FILE.write_text(json.dumps(_DEFAULT, indent=2, ensure_ascii=False))
    return json.loads(CONTROL_FILE.read_text())


def persona(sub: str) -> dict | None:
    """Devuelve los atributos de autorización de una identidad (o None si no existe)."""
    return _load().get("personas", {}).get(sub)


def permitidos(sub: str) -> dict:
    """Resuelve el alcance permitido de una identidad: {areas: [...], projects: [...]}.

    Fail-closed: identidad desconocida => áreas/proyectos VACÍOS (acceso denegado).
    """
    p = persona(sub)
    if p is None:
        return {"areas": [], "projects": []}
    return {"areas": p.get("areas", []), "projects": p.get("projects", [])}


def puede(sub: str, accion: str, recurso: str) -> bool:
    """Decisión ABAC mínima (allow/deny) sobre acción/recurso."""
    p = persona(sub)
    if p is None:
        return False
    # root todo; resto: aún no hay matiz por-acción (Fase 1), se permite si tiene algún alcance
    return "*" in p.get("roles", []) or bool(p.get("areas") or p.get("projects"))
