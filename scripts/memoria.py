#!/usr/bin/env python3
"""memoria.py — memoria unificada en Postgres + pgvector (ADR-0012).

Reemplaza a qdrant_init.py + gateway.py + pdp.py. Un solo motor para:
  - grafo (entidades + aristas),
  - embeddings de entidades (columna en la misma fila),
  - memoria semántica transversal (chunks),
  - acceso por rol via función SECURITY DEFINER memoria.buscar() (enforcement real,
    sin GUC inyectable por el cliente).

Identidad (Fase 1, sin Authentik): control_access.json -> memoria.identidades (materializada
por ingest). El scope se aplica DENTRO de la función SECURITY DEFINER, no en una variable
de sesión que el cliente pueda escribir.

Conexión:
  · búsquedas → rol memoria_app (NO superuser; no puede leer tablas directamente, solo llamar
    a memoria.buscar()).
  · init/ingest (DDL/escritura) → rol postgres (admin), solo con --admin.

Uso:
  python3 scripts/memoria.py init --admin          # crea schema + rol + grants
  python3 scripts/memoria.py ingest --admin        # carga state.db + materializa identidades
  python3 scripts/memoria.py search "texto" --sub emp-mkt
  python3 scripts/memoria.py stats --admin
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
STATE_DB = ROOT / "state.db"
SCHEMA_SQL = Path(__file__).resolve().parent / "schema_memoria.sql"
CONTROL_FILE = Path(__file__).resolve().parent / "control_access.json"

# Por defecto: rol memoria_app (RLS/función activos). El superuser solo con --admin.
PGCONN = os.environ.get("MEMORIA_DATABASE_URL",
                        "postgresql://memoria_app:memoria_app@127.0.0.1:5432/irene")
ADMIN_CONN = os.environ.get("MEMORIA_ADMIN_DATABASE_URL",
                            "postgresql://postgres:postgres@127.0.0.1:5432/irene")
APP_PASSWORD = os.environ.get("MEMORIA_APP_PASSWORD", "memoria_app")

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


# ---------- control de acceso (PDP local) ----------
def permitidos(sub: str) -> dict:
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


# ---------- conexión ----------
def _conn(admin: bool = False):
    url = ADMIN_CONN if admin else PGCONN
    return psycopg.connect(url, autocommit=True)


# ---------- comandos ----------
def init() -> None:
    with _conn(admin=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS memoria")
        # rol de aplicación (NO superuser, sin BYPASSRLS) — reproducible
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname='memoria_app'").fetchone():
            conn.execute("CREATE ROLE memoria_app LOGIN PASSWORD %s NOBYPASSRLS", (APP_PASSWORD,))
        conn.execute("GRANT USAGE ON SCHEMA memoria TO memoria_app")
        conn.execute(SCHEMA_SQL.read_text())
        conn.execute("GRANT EXECUTE ON FUNCTION memoria.buscar(text, vector, int) TO memoria_app")
        print("[ok] schema + rol memoria_app + función SECURITY DEFINER aplicados")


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

    # materializar identidades desde control_access.json
    ids = []
    for sub, p in _load_control()["personas"].items():
        areas = p.get("areas", [])
        projects = p.get("projects", [])
        es_root = "*" in areas or "*" in projects
        ids.append((sub, projects[0] if projects and not es_root else "*",
                    areas if not es_root else [], es_root))

    with _conn(admin=True) as conn:
        conn.execute("TRUNCATE memoria.entidades CASCADE")
        conn.execute("TRUNCATE memoria.chunks CASCADE")
        conn.execute("TRUNCATE memoria.aristas CASCADE")
        conn.execute("TRUNCATE memoria.identidades CASCADE")

        for sub, proj, areas, es_root in ids:
            conn.execute(
                "INSERT INTO memoria.identidades (sub, project_id, area_ids, es_root) "
                "VALUES (%s, %s, %s, %s)",
                (sub, proj, areas, es_root),
            )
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
    print(f"[ok] {len(rows)} entidades + {len(rows)} chunks + {len(ids)} identidades indexados")


def cache_lookup(sub: str, texto: str, umbral: float = 0.95):
    """Devuelve respuesta cacheada si hay un hit semántico (dentro del scope del sub), o None."""
    emb = _embed([texto])[0]
    with _conn(admin=False) as conn:
        row = conn.execute(
            "SELECT respuesta, score FROM memoria.cache_lookup(%s, %s::vector, %s)",
            (sub, emb, umbral),
        ).fetchone()
    if row:
        return row[0], row[1]
    return None, None


def cache_store(sub: str, texto: str, respuesta: str, area_id: str, project_id: str) -> None:
    import hashlib
    emb = _embed([texto])[0]
    with _conn(admin=True) as conn:
        conn.execute(
            "INSERT INTO memoria.cache_semantica (area_id, project_id, prompt_hash, query, respuesta, embedding) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (area_id, project_id, hashlib.sha256(texto.encode()).hexdigest()[:16],
             texto, respuesta, emb),
        )
    print(f"[ok] respuesta cacheada para {area_id}")


def search(texto: str, sub: str) -> None:
    emb = _embed([texto])[0]
    with _conn(admin=False) as conn:
        res = conn.execute(
            "SELECT ref, project_id, area_ids, tipo, estado, score "
            "FROM memoria.buscar(%s, %s::vector, 5)",
            (sub, emb),
        ).fetchall()
    print(f"consulta: '{texto}'  [sub={sub}]  → {len(res)} resultados")
    for row in res:
        print(f"  · {row[0]} ({row[3]}/{row[4] or '-'}) areas={row[2]}  score={row[5]:.4f}")


def stats() -> None:
    with _conn(admin=True) as conn:
        n_ent = conn.execute("SELECT COUNT(*) FROM memoria.entidades").fetchone()[0]
        n_arr = conn.execute("SELECT COUNT(*) FROM memoria.aristas").fetchone()[0]
        n_chk = conn.execute("SELECT COUNT(*) FROM memoria.chunks").fetchone()[0]
        n_ids = conn.execute("SELECT COUNT(*) FROM memoria.identidades").fetchone()[0]
    print(f"memoria Postgres+pgvector: entidades={n_ent} aristas={n_arr} chunks={n_chk} identidades={n_ids}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "ingest", "search", "stats"])
    ap.add_argument("query", nargs="?", default="")
    ap.add_argument("--sub", default="yony", help="identidad (validada por memoria.buscar)")
    ap.add_argument("--admin", action="store_true",
                    help="usar credenciales admin (DDL/escritura); por defecto rol memoria_app")
    args = ap.parse_args()

    if args.cmd == "init":
        init()
    elif args.cmd == "ingest":
        ingest()
    elif args.cmd == "search":
        search(args.query, args.sub)
    elif args.cmd == "stats":
        stats()
    return 0


if __name__ == "__main__":
    sys.exit(main())
