#!/usr/bin/env python3
"""memoria.py — memoria unificada en Postgres + pgvector (ADR-0012).

AUTORIZACIÓN: la identidad se resuelve desde session_user (el rol Postgres que autenticó
la conexión), NO desde un parámetro del cliente. Cada sub de control_access.json mapea a un
rol de BD (memoria_<sub>) vía memoria.identidades.db_role. Las funciones SECURITY DEFINER
(memoria.buscar/cache_lookup) leen session_user y aplican el scope fail-closed.

Fase 1 (sin Authentik): el mapeo sub->rol es la frontera de identidad. El límite honesto
es que los roles comparten una contraseña de app; Fase 2 (Authentik/OIDC) reemplaza esto.

Uso:
  python3 scripts/memoria.py init --admin
  python3 scripts/memoria.py ingest --admin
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

ADMIN_CONN = os.environ.get("MEMORIA_ADMIN_DATABASE_URL",
                            "postgresql://postgres:postgres@127.0.0.1:5432/irene")
HOST = "127.0.0.1"
PORT = "5432"
DBNAME = "irene"

# Contraseñas POR ROL (no compartidas): session_user solo es frontera si cada identidad
# tiene credencial propia. Se generan en init() y se guardan en role_passwords.json (gitignored).
ROLE_PW_FILE = Path(__file__).resolve().parent / "role_passwords.json"

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

_model = None


def _role_passwords() -> dict:
    if ROLE_PW_FILE.exists():
        import json as _json
        return _json.loads(ROLE_PW_FILE.read_text())
    return {}


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding(model_name=MODEL)
    return _model


def _embed(texts: list[str]):
    return [v.tolist() for v in _get_model().embed(texts)]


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


def permitidos(sub: str) -> dict:
    p = _load_control().get("personas", {}).get(sub)
    if p is None:
        return {"areas": [], "projects": []}
    return {"areas": p.get("areas", []), "projects": p.get("projects", [])}


def _db_role(sub: str) -> str:
    return "memoria_" + sub.replace("-", "_")


def _conn(admin: bool = False, sub: str | None = None):
    if admin:
        return psycopg.connect(ADMIN_CONN, autocommit=True)
    role = _db_role(sub)
    pw = _role_passwords().get(role)
    if not pw:
        raise RuntimeError(f"rol {role} sin contraseña (ejecuta init --admin primero)")
    return psycopg.connect(
        f"postgresql://{role}:{pw}@{HOST}:{PORT}/{DBNAME}", autocommit=True)


def init() -> None:
    import secrets
    personas = _load_control()["personas"]
    existing_pw = _role_passwords()
    new_pw = dict(existing_pw)
    changed = False
    for sub in personas:
        role = _db_role(sub)
        if role not in new_pw:
            new_pw[role] = secrets.token_urlsafe(24)
            changed = True
    with _conn(admin=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS memoria")
        for sub in personas:
            role = _db_role(sub)
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                conn.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{new_pw[role]}' NOBYPASSRLS")
            else:
                # rota la contraseña al valor (único) del archivo
                conn.execute(f"ALTER ROLE {role} PASSWORD '{new_pw[role]}'")
            conn.execute("GRANT USAGE ON SCHEMA memoria TO " + role)
        conn.execute(SCHEMA_SQL.read_text())
        # semantic cache (schema + grants) — reproducible
        cache_sql = (Path(__file__).resolve().parent / "schema_semantic_cache.sql").read_text()
        conn.execute(cache_sql)
        for role in [_db_role(s) for s in personas]:
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.buscar(vector, int) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.cache_lookup(vector, float8) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.cache_guardar(text, text, text, text, text, vector) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.invalidar(text) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.core_append(text, text) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.core_replace(text, text) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.agregar_hecho(text, text, text, text, text, vector, text) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.fusionar(text, text) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.consolidar(float8) TO " + role)
    if changed:
        ROLE_PW_FILE.write_text(json.dumps(new_pw, indent=2))
    print(f"[ok] schema + {len(personas)} roles con contraseña ÚNICA + función SECURITY DEFINER (session_user)")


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

    ids = []
    for sub, p in _load_control()["personas"].items():
        areas = p.get("areas", [])
        projects = p.get("projects", [])
        es_root = "*" in areas or "*" in projects
        ids.append((sub, _db_role(sub), projects[0] if projects and not es_root else "*",
                    areas if not es_root else [], es_root))

    with _conn(admin=True) as conn:
        conn.execute("TRUNCATE memoria.entidades CASCADE")
        conn.execute("TRUNCATE memoria.chunks CASCADE")
        conn.execute("TRUNCATE memoria.aristas CASCADE")
        conn.execute("TRUNCATE memoria.identidades CASCADE")

        for sub, role, proj, areas, es_root in ids:
            conn.execute(
                "INSERT INTO memoria.identidades (sub, db_role, project_id, area_ids, es_root) "
                "VALUES (%s, %s, %s, %s, %s)",
                (sub, role, proj, areas, es_root),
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
    print(f"[ok] {len(rows)} entidades + {len(rows)} chunks + {len(ids)} identidades (con db_role)")


def search(texto: str, sub: str) -> None:
    if sub not in _load_control().get("personas", {}):
        print("ERROR: identidad desconocida (fail-closed)", file=sys.stderr)
        sys.exit(2)
    emb = _embed([texto])[0]
    with _conn(admin=False, sub=sub) as conn:
        res = conn.execute(
            "SELECT ref, project_id, area_ids, tipo, estado, score "
            "FROM memoria.buscar(%s::vector, 5)",
            (emb,),
        ).fetchall()
    print(f"consulta: '{texto}'  [sub={sub}]  → {len(res)} resultados")
    for row in res:
        print(f"  · {row[0]} ({row[3]}/{row[4] or '-'}) areas={row[2]}  score={row[5]:.4f}")


def cache_lookup(sub: str, texto: str, umbral: float = 0.95):
    # rechaza umbral inválido (<=0 o >1) que serviría cualquier fila sin filtro de similitud
    if not (0 < umbral <= 1.0):
        return None, None
    emb = _embed([texto])[0]
    with _conn(admin=False, sub=sub) as conn:
        row = conn.execute(
            "SELECT respuesta, score FROM memoria.cache_lookup(%s::vector, %s)",
            (emb, umbral),
        ).fetchone()
    if row:
        return row[0], row[1]
    return None, None


def cache_store(sub: str, texto: str, respuesta: str, area_id: str, project_id: str) -> None:
    import hashlib
    emb = _embed([texto])[0]
    # escritura SECURITY DEFINER con validación de scope (session_user); no usa admin
    with _conn(admin=False, sub=sub) as conn:
        conn.execute(
            "SELECT memoria.cache_guardar(%s, %s, %s, %s, %s, %s::vector)",
            (area_id, project_id, hashlib.sha256(texto.encode()).hexdigest()[:16],
             texto, respuesta, emb),
        )
    print(f"[ok] respuesta cacheada para {area_id}")


def invalidar(sub: str, ref: str) -> None:
    """Retracta un hecho (temporalidad, REQ-MEM-02). Solo el dueño del scope puede."""
    if sub not in _load_control().get("personas", {}):
        print("ERROR: identidad desconocida (fail-closed)", file=sys.stderr)
        sys.exit(2)
    with _conn(admin=False, sub=sub) as conn:
        conn.execute("SELECT memoria.invalidar(%s)", (ref,))
    print(f"[ok] {ref} invalidado (invalid_at = now())")


def core_replace(sub: str, bloque: str, contenido: str) -> None:
    """Working memory in-context (SOTA Letta 'memory blocks'): reemplaza un bloque editable."""
    with _conn(admin=False, sub=sub) as conn:
        conn.execute("SELECT memoria.core_replace(%s, %s)", (bloque, contenido))


def core_append(sub: str, bloque: str, contenido: str) -> None:
    """Working memory in-context: anexa a un bloque editable (core memory)."""
    with _conn(admin=False, sub=sub) as conn:
        conn.execute("SELECT memoria.core_append(%s, %s)", (bloque, contenido))


def extraer_hecho(sub: str, ref: str, tipo: str, area_id: str, project_id: str,
                  contenido: str, conflicto_umbral: float = 0.95) -> str | None:
    """Extrae un hecho a memoria + detecta conflicto (SOTA MOSAIC: cross-check en save).

    Devuelve el ref del vecino semánticamente similar (>= umbral) si existe, o None.
    """
    emb = _embed([contenido])[0]
    with _conn(admin=False, sub=sub) as conn:
        row = conn.execute(
            "SELECT ref, score FROM memoria.buscar(%s::vector, 1)", (emb,)
        ).fetchone()
        conflicto = row[0] if row and row[1] >= conflicto_umbral else None
        conn.execute(
            "SELECT memoria.agregar_hecho(%s, %s, %s, %s, %s, %s::vector, %s)",
            (ref, tipo, project_id, area_id, contenido, emb, conflicto),
        )
    return conflicto


def fusionar(sub: str, ref_origen: str, ref_destino: str) -> None:
    """Merge manual de un hecho redundante en otro (Hybrid Curation-Consolidation)."""
    with _conn(admin=False, sub=sub) as conn:
        conn.execute("SELECT memoria.fusionar(%s, %s)", (ref_origen, ref_destino))
    print(f"[ok] {ref_origen} fusionado en {ref_destino} (origen invalidado)")


def consolidar(sub: str, umbral: float = 0.97) -> int:
    """Consolidación offline: fusiona memorias redundantes (mismo tipo, cosine >= umbral)."""
    with _conn(admin=False, sub=sub) as conn:
        n = conn.execute("SELECT memoria.consolidar(%s)", (umbral,)).fetchone()[0]
    print(f"[ok] {n} memorias redundantes fusionadas")
    return n


def stats() -> None:
    with _conn(admin=True) as conn:
        n_ent = conn.execute("SELECT COUNT(*) FROM memoria.entidades").fetchone()[0]
        n_arr = conn.execute("SELECT COUNT(*) FROM memoria.aristas").fetchone()[0]
        n_chk = conn.execute("SELECT COUNT(*) FROM memoria.chunks").fetchone()[0]
        n_ids = conn.execute("SELECT COUNT(*) FROM memoria.identidades").fetchone()[0]
    print(f"memoria: entidades={n_ent} aristas={n_arr} chunks={n_chk} identidades={n_ids}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "ingest", "search", "stats", "invalidar"])
    ap.add_argument("query", nargs="?", default="")
    ap.add_argument("--sub", default="yony", help="identidad (se mapea a rol de BD, no se pasa a SQL)")
    ap.add_argument("--admin", action="store_true")
    args = ap.parse_args()

    if args.cmd == "init":
        init()
    elif args.cmd == "ingest":
        ingest()
    elif args.cmd == "search":
        search(args.query, args.sub)
    elif args.cmd == "stats":
        stats()
    elif args.cmd == "invalidar":
        invalidar(args.sub, args.query)
    return 0


if __name__ == "__main__":
    sys.exit(main())
