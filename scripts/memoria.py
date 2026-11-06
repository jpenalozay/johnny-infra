#!/usr/bin/env python3
"""memoria.py — memoria unificada en Postgres + pgvector (ADR-0012).

Reemplaza a qdrant_init.py + gateway.py + pdp.py. Un solo motor para:
  - grafo (entidades + aristas),
  - embeddings de entidades (columna en la misma fila),
  - memoria semántica transversal (chunks),
  - acceso por rol via RLS nativo (enforcement) + PDP local (fuente de política).

Identidad/scope (Fase 1, sin Authentik): control_access.json define persona -> areas/projects.
El scope se inyecta en la sesión Postgres (SET app.project_id / app.area_ids) ANTES de consultar;
RLS lo aplica de forma inamovible (fail-closed: sin scope, nada visible).

Uso:
  python3 scripts/memoria.py init                # aplica schema_memoria.sql
  python3 scripts/memoria.py ingest              # carga state.db (38 docs) como entidades+chunks
  python3 scripts/memoria.py search "texto" --sub emp-mkt [--project X] [--area Y]
  python3 scripts/memoria.py stats
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg  # psycopg3 (pip: psycopg[binary])
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parent.parent
STATE_DB = ROOT / "state.db"
SCHEMA_SQL = Path(__file__).resolve().parent / "schema_memoria.sql"
CONTROL_FILE = Path(__file__).resolve().parent / "control_access.json"

PGCONN = os.environ.get("MEMORIA_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/irene")
MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DIM = 384

_model = None


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding(model_name=MODEL)
    return _model


def _embed(texts: list[str]):
    return [v.tolist() for v in _get_model().embed(texts)]


# ---------- control de acceso (PDP local, reemplaza pdp.py) ----------
def permitidos(sub: str) -> dict:
    """Fail-closed: sub desconocido => {areas:[], projects:[]}."""
    data = _load_control()
    p = data.get("personas", {}).get(sub)
    if p is None:
        return {"areas": [], "projects": []}
    return {"areas": p.get("areas", []), "projects": p.get("projects", [])}


def _load_control() -> dict:
    if not CONTROL_FILE.exists():
        CONTROL_FILE.write_text(json.dumps({
            "personas": {
                "yony": {"areas": ["*"], "projects": ["*"], "roles": ["root"]},
                "emp-mkt": {"areas": ["marketing", "docs"], "projects": ["johnny-engineering"]},
                "emp-irene": {"areas": ["negocio", "facturacion", "requisitos"], "projects": ["irene"]},
            }
        }, indent=2, ensure_ascii=False))
    return json.loads(CONTROL_FILE.read_text())


# ---------- conexión / RLS scope ----------
def _conn(scope: tuple[str, str] | None = None):
    conn = psycopg.connect(PGCONN, autocommit=True)
    if scope:
        project_id, area_ids = scope
        # is_local=false => persiste en la sesión (autocommit no la revierte)
        conn.execute("SELECT set_config('app.project_id', %s, false)", (project_id,))
        if area_ids == "*":
            conn.execute("SELECT set_config('app.area_ids', '*', false)")
        else:
            arr = "{" + ",".join(json.loads(area_ids)) + "}"
            conn.execute("SELECT set_config('app.area_ids', %s, false)", (arr,))
    else:
        conn.execute("SELECT set_config('app.project_id', '', false)")
        conn.execute("SELECT set_config('app.area_ids', '{}', false)")
    return conn


def _scope(sub: str) -> tuple[str, str]:
    alc = permitidos(sub)
    areas = alc["areas"]
    projects = alc["projects"]
    if "*" in areas or "*" in projects:
        return ("*", "*")  # root
    proj = projects[0] if projects else ""
    return (proj, json.dumps(areas))


# ---------- comandos ----------
def init() -> None:
    sql = SCHEMA_SQL.read_text()
    conn = _conn(("*", "*"))
    # el schema ya incluye CREATE SCHEMA? no — crear schema primero
    conn.execute("CREATE SCHEMA IF NOT EXISTS memoria")
    # ejecutar el SQL completo (usa psycopg execute; el archivo no tiene placeholders)
    conn.execute(sql)
    print("[ok] schema memoria aplicado (extensión vector + entidades/aristas/chunks + RLS)")


def _rows_state_db() -> list[dict]:
    import sqlite3
    con = sqlite3.connect(STATE_DB)
    con.row_factory = sqlite3.Row
    rows = []
    for r in con.execute("SELECT id, resumen, origen, estado FROM solicitudes"):
        rows.append({"ref": r["id"], "tipo": "solicitud", "project_id": "johnny-engineering",
                     "area_ids": ["solicitudes"], "estado": r["estado"],
                     "texto": f"Solicitud {r['id']}: {r['resumen']} (origen {r['origen'] or '?'})"})
    for r in con.execute("SELECT id, dominio, estado, descripcion FROM requisitos"):
        rows.append({"ref": r["id"], "tipo": "requisito", "project_id": "johnny-engineering",
                     "area_ids": ["requisitos", r["dominio"].lower()], "estado": r["estado"],
                     "texto": f"Requisito {r['id']} [{r['dominio']}]: {r['descripcion']}"})
    for r in con.execute("SELECT id, titulo, status FROM adrs"):
        rows.append({"ref": r["id"], "tipo": "adr", "project_id": "johnny-engineering",
                     "area_ids": ["adr", "decisiones"], "estado": r["status"],
                     "texto": f"ADR {r['id']}: {r['titulo']}"})
    for r in con.execute("SELECT id, tipo, seccion, contenido FROM documentos"):
        rows.append({"ref": f"doc-{r['id']}", "tipo": "documento", "project_id": "johnny-engineering",
                     "area_ids": [r["tipo"]], "estado": None,
                     "texto": f"[{r['tipo']}] {r['seccion'] or ''}: {r['contenido'][:800]}"})
    con.close()
    return rows


def ingest() -> None:
    rows = _rows_state_db()
    embeds = _embed([r["texto"] for r in rows])
    conn = _conn(("*", "*"))
    conn.execute("TRUNCATE memoria.entidades CASCADE")
    for r, emb in zip(rows, embeds):
        conn.execute(
            """INSERT INTO memoria.entidades (ref, tipo, project_id, area_ids, estado, contenido, embedding)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (r["ref"], r["tipo"], r["project_id"], r["area_ids"], r["estado"], r["texto"], emb),
        )
        conn.execute(
            """INSERT INTO memoria.chunks (ref, project_id, area_ids, texto, embedding)
               VALUES (%s, %s, %s, %s, %s)""",
            (r["ref"], r["project_id"], r["area_ids"], r["texto"], emb),
        )
    print(f"[ok] {len(rows)} entidades + {len(rows)} chunks indexados en Postgres+pgvector")


def search(texto: str, sub: str, project_id: str | None, area: str | None) -> None:
    alc = permitidos(sub)
    if not alc["areas"] and not alc["projects"]:
        print("ERROR: identidad sin permisos (fail-closed)", file=sys.stderr)
        sys.exit(2)

    scope = _scope(sub)
    conn = _conn(scope)
    emb = _embed([texto])[0]

    conds = []
    params: list = []
    if project_id:
        conds.append("project_id = %s")
        params.append(project_id)
    if area:
        conds.append("%s = ANY(area_ids)")
        params.append(area)
    where = (" AND " + " AND ".join(conds)) if conds else ""

    # params: filtros primero, luego emb (x2 para <=>)
    sql = (
        "SELECT ref, project_id, area_ids, tipo, estado, "
        "1 - (embedding <=> %s::vector) AS score "
        "FROM memoria.entidades "
        "WHERE 1=1" + where +
        " ORDER BY embedding <=> %s::vector LIMIT 5"
    )
    params_full = params + [emb, emb]

    res = conn.execute(sql, tuple(params_full)).fetchall()
    scope_label = f"sub={sub}" + (f" project={project_id}" if project_id else "") + (f" area={area}" if area else "")
    print(f"consulta: '{texto}'  [{scope_label}]  → {len(res)} resultados")
    for row in res:
        print(f"  · {row[0]} ({row[3]}/{row[4] or '-'}) areas={row[2]}  score={row[5]:.4f}")


def stats() -> None:
    conn = _conn(("*", "*"))
    n_ent = conn.execute("SELECT COUNT(*) FROM memoria.entidades").fetchone()[0]
    n_arr = conn.execute("SELECT COUNT(*) FROM memoria.aristas").fetchone()[0]
    n_chk = conn.execute("SELECT COUNT(*) FROM memoria.chunks").fetchone()[0]
    print(f"memoria Postgres+pgvector: entidades={n_ent} aristas={n_arr} chunks={n_chk}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "ingest", "search", "stats"])
    ap.add_argument("query", nargs="?", default="")
    ap.add_argument("--sub", default="yony", help="identidad (para scope/RLS)")
    ap.add_argument("--project", type=str)
    ap.add_argument("--area", type=str)
    ap.add_argument("--admin", action="store_true",
                    help="usar credenciales admin (DDL: init); por defecto rol memoria_app (RLS activo)")
    args = ap.parse_args()

    global PGCONN
    if args.admin:
        PGCONN = os.environ.get("MEMORIA_ADMIN_DATABASE_URL",
                                "postgresql://postgres:postgres@127.0.0.1:5432/irene")

    if args.cmd == "init":
        init()
    elif args.cmd == "ingest":
        ingest()
    elif args.cmd == "search":
        search(args.query, args.sub, args.project, args.area)
    elif args.cmd == "stats":
        stats()
    return 0


if __name__ == "__main__":
    sys.exit(main())
